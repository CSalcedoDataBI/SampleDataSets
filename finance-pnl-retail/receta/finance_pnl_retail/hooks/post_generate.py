"""
Finance P&L Retail — post-generate business rules.

forge declares the tables and writes the parquet; this hook builds their values, because the
meaning of a P&L does not fit a column definition:

  1. Dimensions       10 countries in 4 regions, 5 product lines, a 22-line chart of accounts
                      (with its subtotals), 3 scenarios and a Spanish daily calendar.
  2. FactVentas       daily sales per country x line x channel, 2023-01-01 .. 2026-09-30:
                      seasonality per line, growth per country, weekday shape, Black Friday,
                      fashion sales, returns, and a 2024 supply shock on electronics cost.
  3. FactMayor        monthly signed P&L (income +, expenses -) per country x line x scenario.
                      Revenue and cost of goods are the exact sum of FactVentas; operating costs
                      are partly FIXED (rent, offices, tech, depreciation, store staff base),
                      allocated to lines by a fixed floor-space key, so small lines and countries
                      can lose money and the P&L changes shape when filtered.
  4. Scenarios        Real; Presupuesto built "at the start of each year" from the prior year's
                      actuals and target growth (optimistic where the year then disappoints);
                      Forecast 2026 = actual Jan-Sep + run-rate Oct-Dec.
  5. Checks           stop the generation when the data does not tell the intended stories.

Deterministic: own NumPy generator, seed 2026.
"""
from __future__ import annotations

import calendar as cal
from datetime import date

import numpy as np
import polars as pl

SEED = 2026
START, CLOSE, CAL_END = date(2023, 1, 1), date(2026, 9, 30), date(2026, 12, 31)

# id, country, region, code, base monthly gross sales (USD, 2023), actual growth, budget growth,
# rent / base sales, has FX exposure
BUS = [
    (1, "Estados Unidos", "Norteamérica", "US", 9.0e6, 0.04, 0.06, 0.045, False),
    (2, "Canadá", "Norteamérica", "CA", 2.2e6, 0.03, 0.04, 0.050, True),
    (3, "México", "Norteamérica", "MX", 2.6e6, 0.14, 0.12, 0.040, True),
    (4, "Colombia", "Latinoamérica", "CO", 1.4e6, 0.16, 0.12, 0.040, True),
    (5, "Chile", "Latinoamérica", "CL", 1.1e6, 0.06, 0.07, 0.045, True),
    (6, "España", "Europa", "ES", 2.4e6, 0.03, 0.04, 0.050, True),
    (7, "Alemania", "Europa", "DE", 3.0e6, -0.05, 0.02, 0.050, True),
    (8, "Reino Unido", "Europa", "UK", 1.8e6, 0.01, 0.05, 0.130, True),
    (9, "Japón", "Asia-Pacífico", "JP", 2.8e6, 0.02, 0.03, 0.055, True),
    (10, "Australia", "Asia-Pacífico", "AU", 1.6e6, 0.05, 0.06, 0.050, True),
]
# id, line, sales share, planned gross margin, discount, returns, average price, floor share, marketing
LINES = [
    (1, "Electrónica", 0.34, 0.28, 0.05, 0.06, 180.0, 0.25, 0.030),
    (2, "Hogar", 0.24, 0.42, 0.06, 0.03, 45.0, 0.25, 0.035),
    (3, "Moda", 0.20, 0.58, 0.10, 0.08, 38.0, 0.22, 0.050),
    (4, "Deportes", 0.14, 0.44, 0.07, 0.04, 55.0, 0.16, 0.040),
    (5, "Juguetes", 0.08, 0.48, 0.08, 0.02, 25.0, 0.12, 0.045),
]
SEASON = np.array([0.85, 0.80, 0.92, 0.95, 1.00, 0.97, 0.98, 1.00, 0.95, 1.02, 1.25, 1.45])
LINE_SEASON = {
    1: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.15, 1.10],
    2: [1] * 12,
    3: [1.10, 0.85, 1, 1.05, 1.05, 0.95, 1.15, 0.95, 1.05, 1, 0.95, 0.95],
    4: [0.80, 0.90, 1.15, 1.25, 1.25, 1.15, 1.00, 0.95, 0.90, 0.85, 0.85, 0.95],
    5: [0.45, 0.40, 0.45, 0.50, 0.55, 0.55, 0.55, 0.60, 0.70, 1.00, 2.40, 3.40],
}
WEEKDAY = np.array([0.92, 0.90, 0.93, 0.97, 1.08, 1.25, 0.95])  # Mon..Sun
WINTER = np.array([1.25, 1.20, 1.05, 0.95, 0.90, 0.95, 1.05, 1.05, 0.95, 0.95, 1.05, 1.20])
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# order, account, type, group, nature
ACCOUNTS = [
    (10, "Ventas brutas", "movimiento", "Ingresos", "variable"),
    (20, "Devoluciones", "movimiento", "Ingresos", "variable"),
    (30, "Descuentos y promociones", "movimiento", "Ingresos", "variable"),
    (40, "Ventas netas", "subtotal", "Ingresos", ""),
    (50, "Coste de la mercancía", "movimiento", "Coste de ventas", "variable"),
    (60, "Logística y almacén", "movimiento", "Coste de ventas", "variable"),
    (70, "Margen bruto", "subtotal", "Coste de ventas", ""),
    (80, "Personal de tienda", "movimiento", "Gastos operativos", "semifija"),
    (90, "Personal de oficinas", "movimiento", "Gastos operativos", "fija"),
    (100, "Alquileres", "movimiento", "Gastos operativos", "fija"),
    (110, "Suministros", "movimiento", "Gastos operativos", "semifija"),
    (120, "Marketing", "movimiento", "Gastos operativos", "variable"),
    (130, "Tecnología", "movimiento", "Gastos operativos", "fija"),
    (140, "Otros gastos generales", "movimiento", "Gastos operativos", "semifija"),
    (150, "EBITDA", "subtotal", "Gastos operativos", ""),
    (160, "Amortizaciones", "movimiento", "Amortizaciones", "fija"),
    (170, "EBIT", "subtotal", "Amortizaciones", ""),
    (180, "Gastos financieros", "movimiento", "Resultado financiero", "fija"),
    (190, "Diferencias de cambio", "movimiento", "Resultado financiero", "aleatoria"),
    (200, "Resultado antes de impuestos", "subtotal", "Resultado financiero", ""),
    (210, "Impuesto sobre beneficios", "movimiento", "Impuestos", "sobre beneficio"),
    (220, "Resultado neto", "subtotal", "Impuestos", ""),
]
ACC_ID = {o: i + 1 for i, (o, *_) in enumerate(ACCOUNTS)}
BU_B = {b[0]: b[4] for b in BUS}
TOTAL_B = sum(BU_B.values())
LINE_BY = {l[0]: l for l in LINES}
BU_BY = {b[0]: b for b in BUS}


def _line_season_norm(line_id: int) -> np.ndarray:
    s = SEASON * np.array(LINE_SEASON[line_id])
    return s / s.mean()


# ---------------------------------------------------------------------------------------- sales
def build_sales(rng: np.random.Generator) -> pl.DataFrame:
    days = np.arange(np.datetime64(START), np.datetime64(CLOSE) + 1)
    nd = len(days)
    years = days.astype("datetime64[Y]").astype(int) + 1970
    months = days.astype("datetime64[M]").astype(int) % 12 + 1
    dom_days = np.array([cal.monthrange(y, m)[1] for y, m in zip(years, months)])
    wd = (days.astype("datetime64[D]").astype(int) + 3) % 7  # 1970-01-01 was a Thursday
    t_years = (years - 2023) + (months - 1) / 12.0
    # weekday shape normalised within each month
    ym = (years - 2023) * 12 + months - 1
    wd_f = WEEKDAY[wd]
    wd_norm = wd_f / (np.bincount(ym, weights=wd_f)[ym] / dom_days)

    frames = []
    bu_margin_adj = {b[0]: rng.normal(0, 0.012) for b in BUS}
    for b in BUS:
        bid, base, g = b[0], b[4], b[5]
        for l in LINES:
            lid, share, gm, disc, ret, price = l[0], l[2], l[3], l[4], l[5], l[6]
            seas = _line_season_norm(lid)[months - 1]
            monthly = base * share * seas * (1 + g) ** t_years
            daily = monthly / dom_days * wd_norm * rng.lognormal(0, 0.10, nd)
            online_share = np.clip(0.18 + 0.03 * t_years, 0, 0.6)
            disc_r = np.full(nd, disc) + np.where(months == 11, 0.05, 0)
            if lid == 3:
                disc_r += np.where(np.isin(months, [1, 7]), 0.12, 0)
            disc_r = np.clip(disc_r + rng.normal(0, 0.006, nd), 0, 0.5)
            shock = np.where((lid == 1) & (years == 2024) & (months >= 4) & (months <= 9), 0.06, 0)
            gm_actual = gm - bu_margin_adj[bid] - shock + rng.normal(0, 0.008, nd)
            for canal, ch in (("Tienda", 1 - online_share), ("Online", online_share)):
                gross = np.round(daily * ch, 2)
                rr = ret * (2.0 if canal == "Online" else 1.0)
                returns = np.round(gross * np.clip(rr + rng.normal(0, 0.004, nd), 0, 0.4), 2)
                discount = np.round(gross * disc_r, 2)
                net = np.round(gross - returns - discount, 2)
                cost = np.round(net * (1 - gm_actual), 2)
                units = np.maximum(1, np.round(gross / price * rng.lognormal(0, 0.05, nd))).astype(np.int64)
                frames.append(pl.DataFrame({
                    "Fecha": days.astype("datetime64[D]"),
                    "UnidadNegocioID": np.full(nd, bid, dtype=np.int64),
                    "LineaID": np.full(nd, lid, dtype=np.int64),
                    "Canal": [canal] * nd,
                    "Unidades": units,
                    "Venta bruta": gross, "Devoluciones": returns, "Descuento": discount,
                    "Venta neta": net, "Coste": cost,
                }))
    return pl.concat(frames).with_columns(pl.col("Fecha").cast(pl.Date)).sort(["Fecha", "UnidadNegocioID", "LineaID", "Canal"])


def monthly_from_sales(sales: pl.DataFrame) -> pl.DataFrame:
    return (sales.with_columns(pl.col("Fecha").dt.truncate("1mo").alias("Mes"))
            .group_by(["Mes", "UnidadNegocioID", "LineaID"])
            .agg(gross=pl.col("Venta bruta").sum(), returns=pl.col("Devoluciones").sum(),
                 disc=pl.col("Descuento").sum(), net=pl.col("Venta neta").sum(), cost=pl.col("Coste").sum(),
                 net_online=pl.when(pl.col("Canal") == "Online").then(pl.col("Venta neta")).otherwise(0).sum())
            .sort(["Mes", "UnidadNegocioID", "LineaID"]))


# ------------------------------------------------------------------------------------------ P&L
def pnl(m: pl.DataFrame, rng: np.random.Generator | None, wage: float) -> pl.DataFrame:
    """Monthly sales aggregate -> long signed P&L (Mes, UnidadNegocioID, LineaID, Orden, Importe).
    rng=None means a plan: no noise and no FX."""
    mes = m["Mes"].to_numpy().astype("datetime64[M]")
    yi = mes.astype("datetime64[Y]").astype(int) + 1970 - 2023
    mo = mes.astype(int) % 12 + 1
    bu = m["UnidadNegocioID"].to_numpy()
    ln = m["LineaID"].to_numpy()
    B = np.array([BU_B[b] for b in bu])
    floor = np.array([LINE_BY[l][7] for l in ln])
    mkt = np.array([LINE_BY[l][8] for l in ln])
    rent = np.array([BU_BY[b][7] for b in bu])
    fx = np.array([BU_BY[b][8] for b in bu])
    net = m["net"].to_numpy()
    online = m["net_online"].to_numpy()
    n = len(m)
    noise = (lambda: rng.lognormal(0, 0.03, n)) if rng is not None else (lambda: np.ones(n))

    acc = {
        10: m["gross"].to_numpy(), 20: -m["returns"].to_numpy(), 30: -m["disc"].to_numpy(),
        50: -m["cost"].to_numpy(),
        60: -((net - online) * 0.035 + online * 0.10),
        80: -(B * 0.07 * floor * (1 + wage) ** yi + 0.03 * net) * noise(),
        90: -(B * 0.025 * floor * (1 + wage) ** yi) * noise(),
        100: -(B * rent * floor * 1.03 ** yi),
        110: -(B * 0.010 * floor * WINTER[mo - 1] + 0.004 * net) * noise(),
        120: -(net * mkt + np.where(mo == 11, B * 0.04 * floor, 0) + np.where(np.isin(mo, [3, 9]), B * 0.015 * floor, 0)) * noise(),
        130: -(0.012 * TOTAL_B * (B / TOTAL_B) * floor * 1.05 ** yi) * noise(),
        140: -(B * 0.012 * floor + 0.008 * net) * noise(),
        160: -(B * 0.030 * floor * 1.02 ** yi),
        180: -(B * 0.008 * floor),
        190: (rng.normal(0, 1, n) * B * 0.004 * floor * fx) if rng is not None else np.zeros(n),
    }
    long = pl.concat([
        pl.DataFrame({"Mes": m["Mes"], "UnidadNegocioID": bu, "LineaID": ln,
                      "Orden": np.full(n, o, dtype=np.int64), "Importe": v.astype(float)})
        for o, v in acc.items()
    ])
    # Tax: 25 % of the earnings before tax of each country, accrued monthly, only in years where the
    # country's annual EBT is positive; spread over lines by net sales.
    ebt = (long.group_by(["Mes", "UnidadNegocioID"]).agg(pl.col("Importe").sum().alias("ebt"))
           .with_columns(pl.col("Mes").dt.year().alias("Y")))
    yearly = ebt.group_by(["UnidadNegocioID", "Y"]).agg(pl.col("ebt").sum().alias("ebtY"))
    ebt = ebt.join(yearly, on=["UnidadNegocioID", "Y"]).with_columns(
        tax=pl.when(pl.col("ebtY") > 0).then(-0.25 * pl.col("ebt")).otherwise(0.0))
    shares = (m.select(["Mes", "UnidadNegocioID", "LineaID", "net"])
              .with_columns((pl.col("net") / pl.col("net").sum().over(["Mes", "UnidadNegocioID"])).alias("w")))
    tax = (shares.join(ebt.select(["Mes", "UnidadNegocioID", "tax"]), on=["Mes", "UnidadNegocioID"])
           .select(["Mes", "UnidadNegocioID", "LineaID", pl.lit(210, dtype=pl.Int64).alias("Orden"),
                    (pl.col("tax") * pl.col("w")).alias("Importe")]))
    return pl.concat([long, tax]).with_columns(pl.col("Importe").round(2))


def budget_sales(actual_m: pl.DataFrame) -> pl.DataFrame:
    """Plan built at the start of each year: prior-year actual of the same month x target growth,
    planned discount/returns rates and planned gross margin (no supply shock)."""
    a = actual_m.with_columns(pl.col("Mes").dt.year().alias("Y"), pl.col("Mes").dt.month().alias("M"))
    rows = []
    for y in (2023, 2024, 2025, 2026):
        for b in BUS:
            bid, g_act, g_bud = b[0], b[5], b[6]
            src = a.filter((pl.col("UnidadNegocioID") == bid) & (pl.col("Y") == (y - 1 if y > 2023 else 2023)))
            factor = (1 + g_bud) if y > 2023 else (1 + g_bud - g_act)
            for r in src.iter_rows(named=True):
                l = LINE_BY[r["LineaID"]]
                gross = r["gross"] * factor
                if r["M"] > 9 and y == 2026:  # prior year exists for every month
                    pass
                disc = gross * (l[4] + (0.05 if r["M"] == 11 else 0) + (0.12 if l[0] == 3 and r["M"] in (1, 7) else 0))
                ret = gross * l[5] * 1.2
                net = gross - disc - ret
                rows.append({"Mes": date(y, r["M"], 1), "UnidadNegocioID": bid, "LineaID": l[0],
                             "gross": gross, "returns": ret, "disc": disc, "net": net,
                             "cost": net * (1 - l[3]), "net_online": net * (0.18 + 0.03 * (y - 2023))})
    return pl.DataFrame(rows).with_columns(pl.col("Mes").cast(pl.Date))


def forecast_sales(actual_m: pl.DataFrame) -> pl.DataFrame:
    """2026: actual Jan-Sep; Oct-Dec = same month of 2025 x the YTD 2026/2025 ratio, at YTD rates."""
    a = actual_m.with_columns(pl.col("Mes").dt.year().alias("Y"), pl.col("Mes").dt.month().alias("M"))
    ytd = (a.filter(pl.col("M") <= 9).group_by(["UnidadNegocioID", "LineaID", "Y"])
           .agg([pl.col(c).sum() for c in ("gross", "returns", "disc", "net", "cost", "net_online")]))
    y26 = ytd.filter(pl.col("Y") == 2026).drop("Y")
    y25 = ytd.filter(pl.col("Y") == 2025).select(["UnidadNegocioID", "LineaID", pl.col("gross").alias("g25")])
    k = y26.join(y25, on=["UnidadNegocioID", "LineaID"]).with_columns(
        ratio=pl.col("gross") / pl.col("g25"), r_ret=pl.col("returns") / pl.col("gross"),
        r_disc=pl.col("disc") / pl.col("gross"), r_cost=pl.col("cost") / pl.col("net"),
        r_onl=pl.col("net_online") / pl.col("net"))
    base = a.filter((pl.col("Y") == 2025) & (pl.col("M") >= 10)).join(
        k.select(["UnidadNegocioID", "LineaID", "ratio", "r_ret", "r_disc", "r_cost", "r_onl"]),
        on=["UnidadNegocioID", "LineaID"])
    fc = base.with_columns((pl.col("gross") * pl.col("ratio")).alias("g")).with_columns(
        Mes=pl.col("Mes").dt.offset_by("1y"), gross=pl.col("g"),
        returns=pl.col("g") * pl.col("r_ret"), disc=pl.col("g") * pl.col("r_disc"))
    fc = fc.with_columns(net=pl.col("gross") - pl.col("returns") - pl.col("disc"))
    fc = fc.with_columns(cost=pl.col("net") * pl.col("r_cost"), net_online=pl.col("net") * pl.col("r_onl"))
    cols = ["Mes", "UnidadNegocioID", "LineaID", "gross", "returns", "disc", "net", "cost", "net_online"]
    return fc.select(cols)


# ------------------------------------------------------------------------------- dimensions
def dims() -> dict[str, pl.DataFrame]:
    days = pl.date_range(START, CAL_END, "1d", eager=True)
    fecha = pl.DataFrame({"Fecha": days}).with_columns(
        pl.col("Fecha").dt.year().cast(pl.Int64).alias("Año"),
        ("T" + pl.col("Fecha").dt.quarter().cast(pl.Utf8)).alias("Trimestre"),
        pl.col("Fecha").dt.month().cast(pl.Int64).alias("Mes número"),
    ).with_columns(
        pl.col("Mes número").map_elements(lambda m: MESES[m - 1], return_dtype=pl.Utf8).alias("Mes"),
        pl.col("Fecha").dt.strftime("%Y-%m").alias("Año mes"),
        pl.col("Fecha").dt.truncate("1mo").alias("Inicio de mes"),
        (pl.col("Fecha").dt.month_end() <= CLOSE).alias("Es mes cerrado"),
    )
    return {
        "DimFecha": fecha,
        "DimUnidadNegocio": pl.DataFrame({"UnidadNegocioID": [b[0] for b in BUS], "País": [b[1] for b in BUS],
                                          "Región": [b[2] for b in BUS], "Código país": [b[3] for b in BUS]}),
        "DimLineaProducto": pl.DataFrame({"LineaID": [l[0] for l in LINES], "Línea": [l[1] for l in LINES],
                                          "Precio medio": [l[6] for l in LINES]}),
        "DimCuenta": pl.DataFrame({"CuentaID": [ACC_ID[a[0]] for a in ACCOUNTS], "Cuenta": [a[1] for a in ACCOUNTS],
                                   "Orden cuenta": [a[0] for a in ACCOUNTS], "Tipo cuenta": [a[2] for a in ACCOUNTS],
                                   "Grupo": [a[3] for a in ACCOUNTS], "Naturaleza": [a[4] for a in ACCOUNTS]}),
        "DimEscenario": pl.DataFrame({"EscenarioID": [1, 2, 3], "Escenario": ["Real", "Presupuesto", "Forecast"]}),
    }


# ----------------------------------------------------------------------------------- checks
def checks(sales: pl.DataFrame, gl: pl.DataFrame) -> list[str]:
    fails = []
    real = gl.filter(pl.col("EscenarioID") == 1)
    # 1. revenue and cost of goods of the GL = sum of FactVentas, to the cent
    s = (sales.with_columns(pl.col("Fecha").dt.truncate("1mo").alias("F"))
         .group_by("F").agg(pl.col("Venta bruta").sum().round(2).alias("g"), pl.col("Coste").sum().round(2).alias("c")))
    gsum = real.filter(pl.col("CuentaID").is_in([ACC_ID[10], ACC_ID[50]])).group_by(["Fecha", "CuentaID"]).agg(pl.col("Importe").sum())
    j = s.join(gsum.filter(pl.col("CuentaID") == ACC_ID[10]).select(["Fecha", pl.col("Importe").alias("gl_g")]), left_on="F", right_on="Fecha")
    j = j.join(gsum.filter(pl.col("CuentaID") == ACC_ID[50]).select(["Fecha", pl.col("Importe").alias("gl_c")]), left_on="F", right_on="Fecha")
    worst = j.select(((pl.col("g") - pl.col("gl_g")).abs().max()).alias("dg"), ((pl.col("c") + pl.col("gl_c")).abs().max()).alias("dc")).row(0)
    if max(worst) > 0.05 * 31 * 10:  # per-row rounding of daily sales, a few cents per month
        fails.append(f"GL revenue/COGS do not reconcile with FactVentas: {worst}")
    ebitda_ids = [ACC_ID[o] for o in (10, 20, 30, 50, 60, 80, 90, 100, 110, 120, 130, 140)]
    e = real.filter(pl.col("CuentaID").is_in(ebitda_ids)).with_columns(pl.col("Fecha").dt.year().alias("Y"))
    uk = e.filter((pl.col("UnidadNegocioID") == 8) & (pl.col("Y") < 2026)).group_by("Y").agg(pl.col("Importe").sum())
    if not (uk["Importe"] < 0).all():
        fails.append(f"Reino Unido should have negative annual EBITDA: {uk.sort('Y').rows()}")
    toys = (e.filter(pl.col("LineaID") == 5).group_by(["Y", "Fecha"]).agg(pl.col("Importe").sum())
            .group_by("Y").agg((pl.col("Importe") < 0).sum().alias("neg"), pl.len().alias("n")))
    bad = toys.filter(pl.col("neg") < pl.min_horizontal(8, pl.col("n") - 1))
    if len(bad):
        fails.append(f"Juguetes should lose money most months: {toys.sort('Y').rows()}")
    gm = (real.filter(pl.col("CuentaID").is_in([ACC_ID[o] for o in (10, 20, 30, 50, 60)]))
          .with_columns(pl.when(pl.col("CuentaID") == ACC_ID[50]).then(pl.lit("c")).when(pl.col("CuentaID") == ACC_ID[60]).then(pl.lit("l")).otherwise(pl.lit("n")).alias("k"))
          .group_by(["LineaID", "k"]).agg(pl.col("Importe").sum()).pivot(on="k", index="LineaID", values="Importe")
          .with_columns(((pl.col("n") + pl.col("c") + pl.col("l")) / pl.col("n")).alias("gm")))
    if gm["gm"].max() - gm["gm"].min() < 0.25:
        fails.append(f"Gross margin range across lines < 25 pts: {gm.select(['LineaID', 'gm']).rows()}")
    return fails


def run(context: dict) -> dict:
    rng = np.random.default_rng(SEED)
    tables = context["tables"]
    tables.update(dims())
    sales = build_sales(rng)
    actual_m = monthly_from_sales(sales)
    real = pnl(actual_m, rng, wage=0.045).with_columns(pl.lit(1, dtype=pl.Int64).alias("EscenarioID"))
    bud = pnl(budget_sales(actual_m), None, wage=0.03).with_columns(pl.lit(2, dtype=pl.Int64).alias("EscenarioID"))
    fc_m = pl.concat([actual_m.filter(pl.col("Mes").dt.year() == 2026), forecast_sales(actual_m)])
    fc = pnl(fc_m, None, wage=0.045).with_columns(pl.lit(3, dtype=pl.Int64).alias("EscenarioID"))
    # Forecast Jan-Sep must equal the actual: take those months from Real
    fc = pl.concat([real.filter(pl.col("Mes").dt.year() == 2026).with_columns(pl.lit(3, dtype=pl.Int64).alias("EscenarioID")),
                    fc.filter(pl.col("Mes").dt.month() >= 10)])
    gl = (pl.concat([real, bud, fc])
          .with_columns(pl.col("Orden").replace_strict(ACC_ID, return_dtype=pl.Int64).alias("CuentaID"))
          .select([pl.col("Mes").alias("Fecha"), "CuentaID", "UnidadNegocioID", "LineaID", "EscenarioID", "Importe"])
          .sort(["Fecha", "EscenarioID", "UnidadNegocioID", "LineaID", "CuentaID"]))
    fails = checks(sales, gl)
    if fails:
        raise RuntimeError("finance_pnl_retail checks failed:\n  - " + "\n  - ".join(fails))
    tables["FactVentas"] = sales
    tables["FactMayor"] = gl
    print(f"[finance_pnl_retail] FactVentas {len(sales):,} rows, FactMayor {len(gl):,} rows, checks passed")
    return context

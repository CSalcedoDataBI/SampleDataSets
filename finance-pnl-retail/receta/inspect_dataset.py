"""Print the stories the finance-pnl-retail dataset must tell, from the parquet files.

  python inspect_dataset.py <folder with the parquet files>
"""
import sys
import polars as pl

d = sys.argv[1]
gl = pl.read_parquet(f"{d}/FactMayor.parquet")
acc = pl.read_parquet(f"{d}/DimCuenta.parquet")
bu = pl.read_parquet(f"{d}/DimUnidadNegocio.parquet")
ln = pl.read_parquet(f"{d}/DimLineaProducto.parquet")
g = gl.join(acc, on="CuentaID").with_columns(pl.col("Fecha").dt.year().alias("Año"))
pl.Config.set_tbl_rows(40); pl.Config.set_tbl_cols(20); pl.Config.set_fmt_str_lengths(30)


def sub(df, upto):
    return df.filter(pl.col("Orden cuenta") < upto)


def pnl(df, by):
    return (df.group_by(by).agg(
        VN=sub(df, 40).filter(pl.col("Orden cuenta") < 40)["Importe"].sum() if False else pl.col("Importe").filter(pl.col("Orden cuenta") < 40).sum(),
        MB=pl.col("Importe").filter(pl.col("Orden cuenta") < 70).sum(),
        EBITDA=pl.col("Importe").filter(pl.col("Orden cuenta") < 150).sum(),
        Neto=pl.col("Importe").sum(),
    ).with_columns((pl.col("MB") / pl.col("VN")).round(3).alias("MB%"), (pl.col("EBITDA") / pl.col("VN")).round(3).alias("EBITDA%"),
                   (pl.col("Neto") / pl.col("VN")).round(3).alias("Neto%"))
     .with_columns([(pl.col(c) / 1e6).round(1) for c in ("VN", "MB", "EBITDA", "Neto")]))


real = g.filter(pl.col("EscenarioID") == 1)
print("== Real por año (M USD)"); print(pnl(real, ["Año"]).sort("Año"))
print("== Real 2025 por país"); print(pnl(real.filter(pl.col("Año") == 2025), ["UnidadNegocioID"]).join(bu, on="UnidadNegocioID").select(["País", "VN", "MB%", "EBITDA%", "Neto%"]).sort("VN", descending=True))
print("== Real 2025 por línea"); print(pnl(real.filter(pl.col("Año") == 2025), ["LineaID"]).join(ln, on="LineaID").select(["Línea", "VN", "MB%", "EBITDA%", "Neto%"]).sort("VN", descending=True))
print("== Electrónica margen bruto por trimestre 2024 (choque de suministro)")
print(pnl(real.filter((pl.col("Año") == 2024) & (pl.col("LineaID") == 1)).with_columns(pl.col("Fecha").dt.quarter().alias("T")), ["T"]).select(["T", "MB%"]).sort("T"))
print("== Real vs Presupuesto 2025 por país (Ventas netas y EBITDA)")
rv = pnl(g.filter((pl.col("Año") == 2025) & (pl.col("EscenarioID") == 1)), ["UnidadNegocioID"]).select(["UnidadNegocioID", "VN", "EBITDA"])
bv = pnl(g.filter((pl.col("Año") == 2025) & (pl.col("EscenarioID") == 2)), ["UnidadNegocioID"]).select(["UnidadNegocioID", pl.col("VN").alias("VN_P"), pl.col("EBITDA").alias("EBITDA_P")])
print(rv.join(bv, on="UnidadNegocioID").join(bu, on="UnidadNegocioID").with_columns(((pl.col("VN") / pl.col("VN_P")) - 1).round(3).alias("ΔVN%")).select(["País", "VN", "VN_P", "ΔVN%", "EBITDA", "EBITDA_P"]).sort("ΔVN%"))
print("== 2026: Real ene-sep, Forecast año completo, Presupuesto año completo")
for s, n in ((1, "Real"), (3, "Forecast"), (2, "Presupuesto")):
    print(n, pnl(g.filter((pl.col("Año") == 2026) & (pl.col("EscenarioID") == s)), ["Año"]).select(["VN", "EBITDA", "Neto"]).row(0))
print("== Meses con EBITDA < 0 de Juguetes, por año")
print(real.filter((pl.col("LineaID") == 5) & (pl.col("Orden cuenta") < 150)).group_by(["Año", "Fecha"]).agg(pl.col("Importe").sum())
      .group_by("Año").agg((pl.col("Importe") < 0).sum().alias("meses<0"), pl.len().alias("meses")).sort("Año"))

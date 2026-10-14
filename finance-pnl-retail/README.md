# Finance P&L Retail

Dataset **sintético** de un retail multinacional para demos de finanzas en Power BI: ventas diarias y
un **libro mayor mensual (P&L)** con Real, Presupuesto y Forecast. Generado con `forge-datakit`
(plantilla en [`receta/`](receta/)) y servible por `raw.githubusercontent` sin autenticación.

- **Empresa:** 10 países en 4 regiones, 5 líneas de producto, tiendas y online. USD.
- **Periodo:** Real de 2023-01-01 a 2026-09-30; Presupuesto 2023-2026 completo; Forecast 2026
  (Real ene-sep + previsión oct-dic). Calendario hasta 2026-12-31.
- **Signo del P&L:** ingresos en positivo, gastos en negativo. `Real − Presupuesto > 0` es bueno en
  cualquier línea.

| Tabla | Filas | Qué es |
|---|---|---|
| `FactMayor` | 84.000 | Mes × cuenta × país × línea × escenario. `Importe` con signo |
| `FactVentas` | 136.900 | Día × país × línea × canal: unidades, venta bruta, devoluciones, descuento, venta neta, coste |
| `DimCuenta` | 22 | Plan de cuentas con orden, `Tipo cuenta` (`movimiento`/`subtotal`), grupo y naturaleza (fija/variable) |
| `DimFecha` | 1.461 | Calendario diario en español, con `Es mes cerrado` |
| `DimUnidadNegocio` | 10 | País y región |
| `DimLineaProducto` | 5 | Línea y precio medio |
| `DimEscenario` | 3 | Real, Presupuesto, Forecast |

Las filas `subtotal` de `DimCuenta` (Ventas netas, Margen bruto, EBITDA, EBIT, Resultado antes de
impuestos, Resultado neto) **no** tienen movimientos en `FactMayor`: se calculan como acumulado de
las cuentas anteriores.

## Lo que el dato cuenta

| Historia | Medido en el Real |
|---|---|
| Margen bruto distinto por línea | 2025: Electrónica 23 %, Hogar 37 %, Deportes 39 %, Juguetes 43 %, Moda 54 % |
| Costes fijos que no siguen a las ventas | Juguetes pierde dinero 9 meses de cada 12 y gana en nov-dic |
| Un país en pérdidas | Reino Unido, EBITDA −4,7 % en 2025 (alquileres altos para su tamaño) |
| Crecimiento desigual | México y Colombia crecen a doble dígito y superan el presupuesto; Alemania cae un 5 % al año |
| Choque de suministro | Electrónica 2024: margen bruto del 23,6 % (T1) al 17,6 % (T2-T3) |
| Campañas | Black Friday (descuento y marketing en noviembre), rebajas de Moda (enero y julio) |
| Presupuesto optimista | 2025: ventas netas por debajo del presupuesto en 8 de 10 países |

## Coherencia

`Ventas brutas` y `Coste de la mercancía` del escenario Real en `FactMayor` son la suma mensual de
`FactVentas`. El hook de la receta lo comprueba en cada generación, junto con las historias de arriba,
y detiene la generación si alguna no se cumple.

## Uso desde Power BI

```m
DataBaseUrl = "https://raw.githubusercontent.com/CSalcedoDataBI/SampleDataSets/main/finance-pnl-retail"

let
    Source = Parquet.Document(Binary.Buffer(Web.Contents(DataBaseUrl, [RelativePath="FactMayor.parquet"])))
in
    Source
```

## Regenerar

Requiere `forge-datakit`. Desde esta carpeta:

```powershell
forge generate -t finance_pnl_retail -d receta -f parquet -o _staging --seed 2026 --validate --no-quality
python receta/inspect_dataset.py _staging/parquet
```

Los valores salen de `receta/finance_pnl_retail/hooks/post_generate.py` con su propia semilla (2026),
así que la misma receta da los mismos bytes de datos. Datos 100 % sintéticos: no hay ninguna persona,
empresa ni cifra real.

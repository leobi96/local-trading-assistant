# Validación del escáner profesional MT5

Fecha: 24 de julio de 2026 UTC.

Se analizaron datos reales de `Axi-US50-Demo` sin enviar órdenes.

## Cobertura

- 10 instrumentos analizados.
- 0 errores de descarga o cálculo.
- 300 barras de 15 minutos y 300 barras de una hora por instrumento.
- Mercados: forex, metales, índices y cripto CFD.

## Snapshot observado

| Símbolo | Acción | Puntuación dominante |
|---|---:|---:|
| XAGUSD | SELL analítico | 75 |
| XAUUSD | SELL analítico | 75 |
| ETHUSD | HOLD | 55 |
| NAS100.fs | HOLD | 60 |
| GBPUSD | HOLD | 45 |
| US500 | HOLD | 45 |
| US30 | HOLD | 25 |
| BTCUSD | HOLD | 20 |
| EURUSD | HOLD | 5 |
| USDJPY | HOLD | 5 |

Las señales cambian con cada barra y este snapshot no debe interpretarse como una
recomendación actual. Ninguna señal `SELL` fue elegible para ejecución porque el
motor conectado sigue siendo long-only.

## Controles verificados

- Puntuaciones alcista y bajista independientes.
- Régimen y calidad separados de la dirección.
- Confirmación de una hora.
- Spread incluido en la calidad.
- Persistencia de señales en SQLite.
- Monitor Windows usando `professional_multi_factor`.
- Pruebas de causalidad sin información futura.

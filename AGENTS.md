# Instrucciones para agentes

## Seguridad

- El proyecto es spot, sin apalancamiento, sin futuros y sin cortos.
- Nunca active trading real por defecto.
- Nunca guarde claves en archivos, SQLite, código o logs.
- Las señales externas nunca pueden saltarse validación ni controles de riesgo.
- Ante duda sobre el estado de una orden, no envíe otra.
- No elimine controles de riesgo para hacer pasar pruebas.

## Desarrollo por fases

- Trabaje en una sola fase y no avance hasta que todas sus pruebas pasen.
- La Fase 1 es estrictamente observadora y no contiene métodos para crear órdenes.
- Mantenga la interfaz ligada exclusivamente a `127.0.0.1`.
- Fechas persistidas en UTC; conversión de presentación en la interfaz.
- Añada pruebas para cada cambio y documente claramente lo pendiente.

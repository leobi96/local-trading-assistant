# Validación local de Axi MT5 Demo

Fecha: 24 de julio de 2026 UTC.

La validación se realizó sin contraseñas, sin `order_send` y sin modificar
posiciones.

## Cuenta

- Terminal: Axi MetaTrader 5 Terminal.
- Servidor: `Axi-US50-Demo`.
- Cuenta mostrada de forma parcial: `****3723`.
- Moneda: USD.
- Balance, equity y margen libre observados: USD 3,000.
- `trade_mode`: demo.

## Instrumentos

`BTCUSD` exige un volumen mínimo de 0.1 BTC. Con el precio observado, la
exposición mínima era superior a USD 6,400, por lo que no respeta el límite de
25% para una cuenta de USD 3,000. El sistema debe mostrar `NO OPERAR`.

`ETHUSD` exige 0.1 ETH y resultó compatible con la cuenta para pruebas. Se
descargaron 300 velas de 15 minutos y 300 velas de una hora.

## Pruebas de seguridad

- La señal real observada fue `HOLD`, puntuación 0.
- La creación de propuesta fue bloqueada por no existir señal `BUY`.
- Un plan independiente de conectividad produjo 0.4 ETH, exposición aproximada
  de USD 748, riesgo aproximado de USD 3.56 y stop obligatorio.
- `order_check` respondió `retcode=0`, `Done`.
- `order_send` no fue llamado.

Después de completar estas comprobaciones, la ejecución asistida demo se habilitó
en `config/default_settings.yaml`. Para una primera orden todavía será necesaria
una señal real `BUY`, revisión del plan y frase manual completa. El modo automático
MT5 y la ejecución real no existen.

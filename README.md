# Local Trading Assistant

Aplicación local, educativa y de código abierto para observar criptomonedas spot,
descargar velas reales mediante CCXT, calcular indicadores técnicos y explicar una
señal `BUY`, `SELL` analítico o `HOLD`. La versión actual incluye las
**Fases 1 a 20**.

No es asesoramiento financiero, no predice el mercado y no promete ganancias. Una
señal técnica, un backtest o una simulación pueden fallar. Esta versión puede
consultar y enviar órdenes limitadas exclusivamente a un sandbox/testnet cuando
se desbloquea explícitamente; no admite trading de producción.

## Funciones disponibles

- Modo observador sin claves privadas.
- Velas públicas de un exchange compatible con CCXT.
- Pares configurables y temporalidades de 15 minutos y 1 hora.
- EMA 20/50, RSI 14, MACD 12/26/9, ATR 14 y volumen promedio 20.
- Confirmación de tendencia de 1 hora y puntuación explicable de 0 a 100.
- Bloqueo de una posible compra por RSI extremo, vela anormal, volumen bajo o datos
  atrasados.
- Persistencia SQLite de velas y señales.
- Interfaz Streamlit limitada a `127.0.0.1`.
- Registro local con eliminación básica de secretos.
- Backtesting desde velas públicas del exchange o archivos CSV.
- Ejecución causal en la apertura de la vela posterior a la señal.
- Comisiones y deslizamiento adverso configurables.
- Capital inicial y puntuaciones de entrada/salida configurables.
- Máximo de 25% del capital asignado por operación; nunca utiliza todo el capital.
- Una posición spot a la vez, sin cortos ni apalancamiento.
- Curva de capital, historial de operaciones y métricas persistidas en SQLite.
- Separación cronológica de desarrollo, validación y fuera de muestra.
- Validación walk-forward opcional con parámetros fijos.
- Paper trading como modo predeterminado, usando precios públicos reales.
- Cuenta virtual persistente, configurable desde $10.
- Uso de bid/ask cuando el exchange los publica.
- Comisiones, deslizamiento y rechazos simulados.
- Motor de riesgo independiente con 0.5% máximo por operación.
- Pérdida diaria máxima de 2%, máximo 25% de capital y una posición.
- Cooldown de 30 minutos después de una pérdida.
- Bloqueo después de tres pérdidas consecutivas y reactivación manual.
- Dimensionamiento por distancia hasta el stop y precisión del mercado.
- Stop ATR o porcentual, take profit mínimo 1.5R y trailing después de 1R.
- Salidas por stop, objetivo, señal contraria y parada de emergencia.
- Recuperación de saldo, posición y controles después de reiniciar el programa.
- Reinicio de cuenta paper únicamente con una frase de confirmación.
- Cliente CCXT sandbox que activa testnet antes de cualquier otra llamada.
- Credenciales de prueba guardadas mediante Windows Credential Manager.
- Consulta de balance y restricciones del mercado sandbox.
- Órdenes limitadas de prueba con confirmación manual y valor máximo configurable.
- Control de saldo que impide ventas en corto.
- Estados pendientes, abiertos, parciales, ejecutados, cancelados y desconocidos.
- Identificadores únicos y control persistente de duplicados.
- Reintentos únicamente para consultas seguras; nunca para crear una orden dudosa.
- Reconciliación entre órdenes locales y órdenes abiertas del exchange.
- Detención automática ante estados desconocidos o inconsistencias.
- Modo asistido limitado al sandbox y desactivado por defecto.
- Señal técnica calculada con velas del mismo testnet de ejecución.
- Propuestas persistentes con entrada, cantidad, stop, objetivo, riesgo y costes.
- Caducidad automática y revalidación de precio, saldo, spread y riesgo.
- Frase única por propuesta antes de enviar la orden.
- Una propuesta confirmada no puede enviarse dos veces.
- Parada coordinada que bloquea primero y después intenta cancelar órdenes conocidas.
- Evaluación automática de 30 días, 100 operaciones, resultado, expectativa y drawdown.
- Gate de pruebas aprobadas y prueba sandbox completa.
- Modo automático sandbox con estado persistente y bloqueado por defecto.
- Doble desbloqueo mediante YAML, `LIVE_TRADING=true` y frase en la interfaz.
- Cooldown entre ciclos y nueva evaluación de todos los gates en cada ciclo.
- Emergencia automática persistente que exige recuperación y nuevo desbloqueo.
- Conector Axi MetaTrader 5 estrictamente de solo lectura y cuenta demo.
- Consulta local de balance, equity, margen disponible, precios y velas MT5.
- Notificaciones nativas de Windows para señales `BUY` que superen el umbral.
- Botón de notificación para abrir la revisión local, sin ejecución directa.
- Cooldown y huella persistente para evitar avisos duplicados.
- Monitor MT5 local que puede ejecutarse independientemente de Streamlit.
- Propuestas de compra MT5 demo con volumen, entrada, stop, objetivo y riesgo.
- Dimensionamiento MT5 mediante pérdida calculada por el terminal para un lote.
- Límites independientes de riesgo, margen y exposición nocional.
- `order_check` obligatorio antes de cualquier envío a la cuenta demo.
- Confirmación manual exacta y orden con stop loss y take profit incluidos.
- Persistencia, control de duplicados, reconciliación y parada de emergencia MT5.
- Escáner profesional de forex, metales, índices y cripto CFD sobre MT5.
- Ranking alcista y bajista separado para no disfrazar neutralidad como compra.
- Clasificación de régimen: tendencia, rango, transición o alta volatilidad.
- ADX/DMI, Bollinger, estocástico, retornos, volatilidad realizada y estructura.
- Soportes, resistencias, pendiente, participación y 18 patrones de velas.
- Patrones alcistas y bajistas medidos sobre barras cerradas, con fuerza y contexto.
- Puntuación de calidad independiente de la puntuación direccional.
- Panel de velas con EMA, Bollinger, soporte y resistencia.
- Persistencia local de cada análisis profesional como señal auditable.
- Worker continuo para automático MT5 demo, bloqueado hasta activación manual.
- Procesamiento exclusivo de velas cerradas y deduplicación por símbolo/fecha.
- Selección de la mejor señal BUY por puntuación, calidad y confianza.
- Máximo de tres entradas automáticas diarias y una posición global.
- Notificación emergente de envío, bloqueo o solicitud de ayuda humana.
- Heartbeat del worker, parada persistente y recuperación manual.
- Modo Fácil con semáforo, mejor oportunidad e instrucciones breves.
- Evidencia histórica causal de patrones por instrumento y régimen.
- Coste estimado descontado, muestra, acierto neto y retorno promedio.
- Patrones débiles o sin muestra suficiente no suman puntos de confirmación.
- Ciclo MT5 demo programado cada 60 segundos, descontando el tiempo de análisis.
- Gestión persistente de una compra abierta, incluso si caduca el desbloqueo.
- Break-even desde 1R y trailing ATR que nunca puede reducir el stop protegido.
- Cierre total de una compra por señal bajista fuerte, sin abrir una posición corta.
- Registro persistente de cada ciclo automático, incluso `HOLD` y `LOCKED`.
- Panel en vivo que se actualiza cada cinco segundos sin escaneos duplicados.
- Historial visible de hora, decisión, símbolo y motivo de los últimos ciclos.
- Avisos privados al celular mediante Telegram para compras demo, stops elevados,
  cierres, resultado neto, bloqueos y solicitudes de ayuda humana.
- Cola SQLite de avisos con deduplicación y reintentos; un fallo de Telegram nunca
  reenvía una orden ni modifica el motor de riesgo.
- Token de Telegram guardado exclusivamente en Windows Credential Manager.
- Heartbeat móvil configurable para confirmar que el worker sigue ejecutándose.
- Detección de cierres por stop loss, take profit o intervención manual y consulta
  del resultado neto registrado por MT5.
- Perfil técnico MT5 demo limitado a USD 50,000 para validar aperturas, stops,
  objetivos, trailing, cierres y notificaciones.
- Riesgo inicial máximo de USD 250, exposición máxima de USD 12,500 y pérdida
  diaria máxima de USD 1,000 para la prueba técnica.
- Explicación del capital aproximado exigido por el lote mínimo cuando una
  operación resulta inviable por riesgo, exposición o margen.
- Autorización manual válida durante 7 días y aviso Telegram único cuando
  caduca; nunca se renueva silenciosamente.
- Registro persistente de cada candidato por símbolo y vela. Si la señal mejor
  puntuada no cabe por su contrato mínimo, se prueba la siguiente señal viable
  sin duplicar decisiones ni órdenes.

Las tablas de fases futuras existen para estabilizar el esquema, pero todavía no
hay ejecución de producción. El modo automático implementado solo apunta al
sandbox de criptomonedas. MT5 solo puede crear órdenes cuando se habilita
deliberadamente la ejecución demo; las cuentas reales continúan prohibidas.

## Requisitos e instalación en Windows

Se recomienda Python 3.12 estable. Desde PowerShell, en la raíz del proyecto:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Si la política de PowerShell impide activar el entorno, puede llamar directamente
a `.\.venv\Scripts\python.exe`.

## Ejecutar

Con el entorno activo:

```powershell
python -m streamlit run app.py --server.address 127.0.0.1
```

También puede ejecutar `start_windows.bat`. Abra
`http://127.0.0.1:8501`. No cambie la dirección a `0.0.0.0`: eso expondría la
interfaz a otras máquinas.

La configuración está en `config/default_settings.yaml`. El exchange inicial es
Kraken y los símbolos son configurables. Algunos exchanges no publican todos los
pares; un error de símbolo se mostrará sin crear ninguna operación.

## Pruebas

```powershell
python -m pytest
```

Las pruebas no falsifican resultados de rentabilidad: verifican cálculos,
ausencia de información futura en indicadores, señales, datos UTC, esquema,
redacción de secretos y que el modo real sea imposible. En Fase 2 también verifican
ejecución en la vela siguiente, causalidad de ambas temporalidades, comisiones,
deslizamiento, tamaño máximo, métricas, CSV, paginación y divisiones cronológicas.
En Fase 3 cubren precisión, capital pequeño, stop obligatorio, señal pasando por
riesgo, pérdida diaria, tres pérdidas, cooldown, duplicados, persistencia,
comisiones, rechazos, trailing, señal contraria y emergencia.
En Fase 4 verifican que sandbox sea la primera llamada, Keyring, límites, saldo,
precisión, parciales, rechazos, cancelación, duplicados, reintentos seguros,
estados desconocidos y reconciliación.
En Fase 5 verifican confirmación incorrecta, confirmación única, caducidad,
cambios de precio y saldo, recuperación de propuestas, bloqueo por emergencia y
cancelación coordinada.
En Fase 6 verifican gates de preparación, frase, caducidad, cooldown y emergencia.
En Fase 7 verifican el rechazo de cuentas MT5 reales, la ausencia de métodos de
órdenes, lectura de velas y precios, umbral de alertas, cooldown, duplicados y que
el botón de revisión solo utilice `127.0.0.1`.
En Fase 8 verifican riesgo MT5 por lote, exposición nocional, margen, capital
pequeño, spread, stop obligatorio, `order_check`, confirmación manual, duplicados,
estado desconocido, emergencia y prohibición de ejecución real.
En Fase 9 verifican causalidad de los indicadores avanzados, puntuaciones
acotadas, régimen, calidad, spread, metadatos y rechazo de barras atrasadas.
En Fase 10 verifican activación manual, HOLD sin orden, entrada BUY única por
vela, posición global, estado desconocido, ayuda humana, emergencia y prohibición
estructural de cuenta real.
En Fase 11 verifican los 18 patrones de velas soportados, evidencia explicable,
ausencia de información futura y rechazo de formas débiles sin contexto.
En Fase 12 verifican horizonte completo, descuento de costes, muestra mínima,
persistencia de evidencia y que las notificaciones continúen limitadas a localhost.
En Fase 13 verifican break-even, trailing no decreciente, stop y objetivo
obligatorios, cierre único por señal contraria, estado dudoso sin reintento,
prohibición de posiciones cortas y ciclo configurado a 60 segundos.
En Fase 14 verifican persistencia cronológica de ciclos, visibilidad de `HOLD`,
registro aun estando bloqueado y resumen del mejor análisis para la pantalla en vivo.
En Fase 15 verifican almacenamiento seguro del token, cola persistente,
deduplicación, reintentos con secretos redactados, heartbeat, avisos de compra y
cierre, resultado neto y detección de cierres remotos sin abrir posiciones cortas.
En Fase 16 verifican el límite configurable de capital, el diagnóstico del capital
mínimo necesario y que una cuenta pequeña nunca provoque un aumento artificial
del riesgo.
En Fase 17 se introdujo el perfil técnico demo; actualmente está configurado
para USD 50,000 y autorización de siete días,
el aviso único de caducidad, la persistencia de decisiones y que un candidato
inviable no impida evaluar el siguiente candidato compatible.
En Fase 18 verifican una watchlist controlada de 17 instrumentos MT5 demo,
incluidos diez pares Forex, sin duplicados y conservando el aislamiento de
errores por símbolo.
En Fase 19 verifican recuperación automática de desconexiones MT5 ocurridas
antes de cualquier envío, deduplicación de avisos de caída y recuperación, y
autorización demo desatendida durante siete días. Cualquier duda posterior a un
envío continúa deteniendo el motor y exige conciliación humana.
Las propuestas manuales MT5 demo pueden confirmarse durante 30 minutos, pero
precio, saldo, posiciones, stop y volumen se recalculan inmediatamente antes
del envío; una variación incompatible las marca como obsoletas.
En Fase 20 verifican lectura multitemporal con velas cerradas: D1 y H4 calculan
zonas previas de oferta/demanda mediante máximos, mínimos y ATR; H1 clasifica
estructura; M15 exige confirmación de ruptura y M5 activa el disparo de entrada.
Las zonas excluyen explícitamente la vela de decisión para evitar información
futura. Una nueva compra automática requiere la secuencia completa alineada.
En Fase 21 los 17 mercados continúan bajo observación, pero el worker calcula
dinámicamente cuáles admiten el lote mínimo dentro del capital operativo y del
límite de exposición. La conversión del nocional usa el cálculo de MT5 en la
moneda de la cuenta. Una señal incompatible se identifica como bloqueada por
capital antes de preparar una orden y nunca provoca un aumento de riesgo.
En Fase 22 el cliente detecta el desfase horario del servidor MT5 frente a UTC,
normaliza ticks y barras, y selecciona velas cerradas mediante la duración de
cada temporalidad. Cualquier timestamp futuro, reloj no reconciliable o serie
atrasada bloquea el análisis antes de preparar una orden.
En Fase 23 las pre-señales alcistas rechazadas se registran en un laboratorio
en sombra. Cada candidato queda deduplicado por símbolo, temporalidad y vela,
con los filtros que impidieron la entrada. Su resultado se resuelve únicamente
cuando ya cerraron las cuatro velas posteriores configuradas, descontando el
coste estimado. Esta medición nunca crea órdenes ni cambia los controles.
En Fase 24 la confirmación multitemporal deja de exigir simultaneidad absoluta.
D1/H4 y H1 mantienen el contexto; una ruptura M15 arma una oportunidad
persistente durante las tres velas posteriores y M5 puede activarla dentro de
esa ventana. Al dispararse, la señal conserva el umbral técnico de 70 y todavía
debe superar capital, spread, stop, tamaño, duplicados, límites diarios y
emergencia. Oferta D1/H4, sesgo superior bajista o una estructura H1 no alcista
cancelan inmediatamente la oportunidad.
En Fase 25 el worker ordena los candidatos compatibles mediante evidencia neta
acumulada en sombra, sin convertir esa evidencia en un atajo de ejecución.
También deduplica por vela los avisos repetidos de capital insuficiente, muestra
el resultado realizado de cada ticket y compara de forma observacional la
ventana M15 activa de tres velas con una alternativa de cuatro. Un laboratorio
bajista mide movimientos descendentes hipotéticos, pero no crea ventas en
corto, no habilita apalancamiento y no modifica las reglas demo.
En Fase 26 la auditoría convierte recursivamente fechas, enumeraciones, modelos
y valores numéricos especiales a JSON seguro antes de escribir en SQLite. Esto
evita que una BUY rechazada por capital detenga el worker solamente al registrar
su explicación. Los fallos inesperados del escáner ocurridos antes de preparar
una orden se reintentan como máximo tres veces; al tercer fallo consecutivo se
activa ayuda humana. Una excepción posterior a un posible envío conserva la
regla estricta de detenerse y no repetir la orden.

La pantalla distingue ciclos activos de ciclos detenidos durante las últimas
24 horas y muestra cada instrumento excluido con su motivo. Una vez sincronizado
el reloj del broker, un símbolo con tick atrasado se informa como precio no
reciente o mercado cerrado, sin confundirlo con un cambio del huso horario y sin
aceptar velas dudosas.

SQLite utiliza modo WAL, espera de bloqueo de 30 segundos y conexiones
verificadas para que la interfaz, el worker y los informes puedan leer a la vez.
Si aun así no se puede persistir una parada de emergencia, el worker conserva
un bloqueo en memoria y reintenta guardarlo; nunca continúa evaluando órdenes
mientras la parada no haya quedado registrada.
En Fase 27 cada símbolo avanza por un embudo persistente de oportunidades:
mercado con datos recientes, capital compatible, puntuación, contexto D1/H4/H1,
confirmación M15, disparo M5, aprobación de riesgo y orden enviada. La clave usa
símbolo, temporalidad y vela cerrada, por lo que revisar la misma vela cada
minuto no infla las estadísticas. El panel muestra el principal punto de
descarte y conserva la etapa máxima alcanzada.

La disponibilidad diferencia `ABIERTO`, `CERRADO`, `DATOS ATRASADOS` y `ERROR`.
Cripto permanece configurada como sesión continua; para los demás mercados se
usa una ventana semanal UTC configurable, pero los ticks y velas del broker
siempre tienen la última palabra. Telegram avisa una sola vez al avanzar hasta
M15, informa cobertura baja sin repetirla durante el mismo día y genera un
resumen diario después de la hora local configurada. Ninguno de estos avisos
prepara o envía órdenes.

### Validación fuera de muestra de Fase 29

La Fase 29 congela cortes temporales comunes de desarrollo (60 %), validación
(20 %) y fuera de muestra (20 %) sobre oportunidades resueltas. Evalúa cada
combinación símbolo × ventana UTC sin mezclar observaciones futuras en los
periodos anteriores. También ejecuta tres pliegues walk-forward expansivos y
recalcula el resultado con costes estimados normales, adversos y extremos
(1×, 1.5× y 2×).

Cada combinación se clasifica como `INSUFICIENTE`, `RECHAZADA`, `PROMETEDORA`
o `VALIDADA FUERA DE MUESTRA`. El resumen se persiste como una sola instantánea
y se renueva cada 15 minutos para que la interfaz no recalcule cientos de filas
cada cinco segundos. **Modo Fácil** permite descargar el informe CSV.

La clasificación es exclusivamente observacional: no modifica el ranking, no
aplica filtros automáticamente y no prepara órdenes. Cortos, apalancamiento y
cuenta real continúan desactivados. Una validación positiva reduce el riesgo de
autoengaño estadístico, pero no garantiza resultados futuros.

### Rotación de mercados de Fase 30

La Fase 30 amplía la lista a 61 candidatos líquidos publicados por Axi demo.
Antes de descargar barras, cada minuto comprueba precio reciente, estado de
negociación, familia del contrato, spread, lote mínimo y exposición convertida
a USD. Actualmente pueden rotar Forex, mercados cash y criptomonedas; cualquier
símbolo bajo `ROW_FUTURES` se rechaza de forma explícita.

El escáner analiza como máximo 12 instrumentos por ciclo (5 Forex, 3 cash y
4 cripto) y rota el subconjunto cada minuto. Esto permite cubrir progresivamente
un universo mayor sin hacer que un ciclo tarde más que el intervalo del worker.
Los instrumentos compatibles que quedan fuera de un ciclo se conservan para
los siguientes; no se consideran bloqueados definitivamente.

Ser seleccionado solo permite calcular indicadores. La orden todavía exige
señal, contexto multitemporal, motor de riesgo, stop, objetivo, ausencia de
duplicados y capital suficiente. El programa nunca aumenta el 25 % de exposición
para alcanzar el lote mínimo.

### Evidencia segmentada de Fase 28

Los resultados resueltos del laboratorio en sombra se comparan por símbolo,
ventana horaria UTC y bloqueo principal. El informe usa únicamente velas
cerradas posteriores a la señal y muestra acierto con intervalo de confianza,
retorno neto medio, excursiones y profit factor. Los retornos ya descuentan el
coste estimado configurado y se pueden descargar como CSV desde **Modo Fácil**.

La evidencia se etiqueta como insuficiente hasta alcanzar 50 resultados en
total y 20 dentro de cada grupo. Alcanzar esas cantidades solamente permite una
revisión humana: la calibración automática permanece desactivada, no se cambia
ningún filtro de ejecución y no se habilitan cortos, apalancamiento ni cuenta
real. Una tendencia estadística observada tampoco promete que se repetirá.

### Universo dinámico y auditoría de Fase 25

**Modo Fácil** clasifica cada instrumento como validado positivo, prometedor,
sin muestra, precaución o no compatible con el capital. Para ser validado
positivo necesita al menos 30 resultados resueltos, retorno neto medio positivo
y profit factor mínimo de 1. La clasificación solo decide qué candidato BUY
compatible se revisa primero. Capital, spread, stop, tamaño, límite diario,
posición única, duplicados y emergencia conservan autoridad final.

Los cierres confirmados por MT5 aparecen con ticket, entrada, salida, volumen y
ganancia o pérdida realizada. Los avisos `CAPITAL_BLOCKED` se guardan una vez
por símbolo, temporalidad y vela; los ciclos siguientes muestran espera en vez
de repetir la misma alerta.

La comparación de tres contra cuatro velas y el laboratorio bajista son
experimentos aislados. No cambian la ventana activa ni autorizan cortos. Cualquier
decisión futura sobre esos parámetros requiere una muestra suficiente,
resultados netos después de costes y pruebas específicas.

### Secuencia persistente MT5

**Modo Fácil** muestra oportunidades armadas, activaciones acumuladas, duración
de la ventana e historial de estados. Cada confirmación M15 posee una clave
única, por lo que no puede crear órdenes repetidas. Los estados son:

- `ARMED`: contexto válido; espera el disparo M5.
- `TRIGGERED`: M5 activó la señal y fue enviada a los controles existentes.
- `EXPIRED`: M5 no apareció dentro de la ventana configurada.
- `CANCELLED`: D1/H4 o H1 invalidaron la hipótesis alcista.

La secuencia persistente solo prepara compras demo. `SELL` continúa siendo una
señal defensiva o una salida de una compra existente; las posiciones cortas,
apalancamiento y cuenta real permanecen prohibidos.

### Laboratorio en sombra MT5

La pantalla **Modo Fácil** muestra cuántas oportunidades rechazadas continúan
en seguimiento, cuántas ya tienen horizonte completo, su proporción favorable
y el retorno neto medio hipotético. Un resultado favorable en sombra no
significa que una operación real hubiera obtenido el mismo resultado: no
reproduce stops, liquidez ni ejecución parcial.

La configuración se encuentra en `mt5_shadow`. De forma predeterminada exige
una puntuación alcista mínima de 55, calidad mínima de 70, cuatro barras futuras
completamente cerradas y descuenta 0.04 % de costes de ida y vuelta. No se
recomienda modificar filtros de entrada hasta resolver al menos 30 muestras.
El laboratorio no cuenta como paper trading, no incrementa el número de
operaciones y no puede llamar al motor de ejecución.

### Integridad temporal MT5

La pantalla **Modo Fácil** muestra el estado de sincronización, el desfase
detectado y la última vela cerrada en la zona horaria configurada. El servidor
puede cambiar entre UTC+2 y UTC+3; el offset no está fijado manualmente y se
calcula de nuevo con precios actuales. Las fechas persistidas continúan
normalizadas a UTC.

El cierre de una vela ya no se deduce eliminando siempre la última fila. El
programa compara la apertura UTC con la duración de `5m`, `15m`, `1h`, `4h` o
`1d`. Una barra se utiliza solamente cuando su periodo terminó.

### Lectura multitemporal MT5

La pantalla en vivo muestra cinco estados:

- `D1/H4 zona`: demanda, oferta o neutral.
- `D1/H4 sesgo`: dirección coincidente de ambas temporalidades.
- `H1 estructura`: máximos/mínimos crecientes, decrecientes o transición.
- `M15 confirma`: ruptura alcista confirmada con una vela cerrada.
- `M5 entrada`: ruptura de máximos recientes para sincronizar la entrada.

Esta jerarquía es un filtro técnico configurable, no una garantía de que el
precio continuará en la dirección esperada. Los cortos y el apalancamiento
permanecen prohibidos.

## Automático continuo MT5 demo

El automático MT5 está disponible exclusivamente contra una cuenta que el
terminal identifique como `demo`. No utiliza `LIVE_TRADING`, no admite cuenta real,
no vende en corto y no abre una segunda posición.

Inicie:

1. `start_windows.bat` para la interfaz.
2. `start_mt5_automatic_windows.bat` para el worker continuo.
3. Abra **Automático MT5**.
4. Revise estado, worker, cuenta y límites.
5. Escriba `ACTIVAR AUTOMATICO MT5 DEMO`.

El worker se inicia bloqueado aunque la configuración esté habilitada. Después de
la frase:

1. Comprueba el heartbeat y la cuenta demo.
2. Descarga barras cerradas de 15 minutos y una hora.
3. Valida 61 candidatos y rota hasta 12 mercados aptos para ese ciclo.
4. Clasifica cada mercado como compatible o solo observación según capital y
   lote mínimo.
5. Descarta `HOLD`, `SELL`, baja calidad, spreads altos y velas repetidas.
6. Prioriza la señal BUY más fuerte entre los mercados compatibles.
7. Comprueba que no haya ninguna posición abierta.
8. Calcula volumen, stop, objetivo, exposición y margen.
9. Ejecuta `order_check`.
10. Envía una sola orden demo con stop loss y take profit remotos.
11. Notifica el símbolo operado y los niveles de protección.

No ejecute simultáneamente `start_notifications_windows.bat` cuando el worker
automático esté activo, porque el worker ya genera sus propias notificaciones.

El automático se desarma y pide ayuda humana cuando:

- la cuenta activa no es demo;
- el terminal se desconecta;
- una orden queda `UNKNOWN`;
- MT5 o `order_check` rechazan la solicitud;
- el motor local detecta una inconsistencia;
- se activa la parada de emergencia.

Ante ayuda humana, abra MT5, revise posiciones, órdenes e historial, determine el
estado del ticket y no envíe otra orden. Después de cerrar o reconciliar cualquier
posición manual, escriba `RESTABLECER AUTOMATICO MT5 DEMO`. El botón verifica que
no existan posiciones ni órdenes `UNKNOWN`, reanuda el motor MT5 y limpia la
alarma automática en un solo paso. El sistema permanece bloqueado hasta una nueva
activación.

El stop y take profit remotos protegen la entrada aunque Streamlit se cierre. El
worker revisa cada minuto una compra abierta: desde 1R puede elevar el stop a
break-even y después seguir el precio mediante ATR. Nunca puede bajar un stop ya
protegido. Una señal `SELL` fuerte y de calidad puede cerrar completamente esa
compra; no abre una venta en corto.

### Gestión autónoma de posiciones MT5 demo

Después del desbloqueo manual inicial, el worker funciona sin botones por ciclo:

1. Cada ciclo comienza aproximadamente cada 60 segundos. El tiempo consumido por
   el análisis se descuenta del intervalo en lugar de sumarse a él.
2. Las entradas continúan basadas en barras cerradas de 15 minutos y confirmación
   de una hora; revisar cada minuto no convierte una vela incompleta en señal.
3. Con una compra abierta, el precio bid se consulta en cada ciclo.
4. Al alcanzar 1R, el stop puede subir como mínimo hasta la entrada.
5. El trailing utiliza ATR y solo acepta mejoras del stop.
6. Una señal bajista de al menos 70/100 y calidad mínima de 70 puede cerrar la
   compra completa.
7. `SELL` jamás abre un corto. Si no existe una compra, es solo información.
8. Ante resultado desconocido de cierre o modificación, el motor se detiene y
   no repite la solicitud.
9. Solo administra posiciones creadas con el `magic_number` del programa. Una
   posición manual o externa nunca se modifica y exige revisión humana.

La gestión protectora de una posición ya registrada puede continuar cuando
caduca el tiempo de desbloqueo para nuevas entradas. Una emergencia o solicitud
de ayuda humana bloquea cualquier acción automática hasta reconciliar MT5.

## Modo Fácil

**Modo Fácil** es ahora la primera sección de la aplicación y el destino de las
notificaciones. Resume el estado en:

- Verde: automático demo activo y worker en línea.
- Amarillo: análisis disponible, pero automático bloqueado o sin entrada.
- Rojo: worker desconectado, emergencia o ayuda humana.

El botón **ANALIZAR MERCADOS AHORA** solo descarga y analiza; no crea órdenes.
La pantalla muestra una única mejor oportunidad, explicación corta, calidad,
confianza, régimen y evidencia de los patrones actuales. La activación demo
conserva la frase exacta y la parada de emergencia.

### Actividad automática en vivo

La parte superior de **Modo Fácil** se actualiza sola cada cinco segundos mediante
un fragmento local de Streamlit. No recarga toda la aplicación y no ejecuta un
segundo análisis. Solo consulta los resultados persistidos por el worker.

El worker sigue iniciando sus ciclos aproximadamente cada 60 segundos. Después
de cada ciclo guarda:

- hora de inicio y finalización;
- acción (`HOLD`, `SUBMITTED`, `POSITION_MONITORED`, `STOP_RAISED`,
  `LONG_CLOSED`, `BLOCKED`, `LOCKED` o `ERROR`);
- símbolo involucrado;
- cantidad de instrumentos evaluados y errores excluidos;
- mejor análisis, puntuación, calidad y motivos;
- explicación sencilla de lo que hizo o por qué no operó.

La pantalla muestra una estimación para el próximo ciclo y los últimos diez
resultados. El análisis manual detallado permanece disponible como opción, pero
ya no es necesario pulsarlo ni recargar el navegador para observar al bot.

La evidencia histórica se calcula únicamente con ocurrencias cuyo horizonte
posterior de cinco barras ya terminó. Para una señal actual no se usan barras
futuras. A cada resultado direccional se resta
`estimated_round_trip_cost_rate`, configurable porque el spread histórico exacto
no está disponible en las barras MT5. Los estados son:

- `SUPPORTED`: muestra mínima, acierto y expectativa neta suficientes.
- `WEAK`: tiene muestra, pero su resultado neto no supera los límites.
- `INSUFFICIENT`: no tiene suficientes casos comparables.

Un patrón actual solo recibe los puntos de `candle_confirmation` cuando está
respaldado en el mismo régimen. Esto no garantiza que vuelva a funcionar y no
autoriza una orden directa.

## Centro de análisis profesional

Abra **Análisis profesional** y pulse **Escanear watchlist con datos reales**.
El escáner consulta 300 barras de 15 minutos y 300 barras de una hora por
instrumento mediante el terminal MT5 local. La API oficial de MetaTrader expone
las barras y la lista de símbolos disponibles; no se obtienen de capturas de
pantalla ni automatización visual.

La lista de candidatos validada en `Axi-US50-Demo` contiene 21 pares Forex,
2 metales, 9 mercados cash y 29 criptomonedas. En cada ciclo el panel muestra
cuántos son compatibles con el capital, cuáles fueron seleccionados y por qué
se excluyó el resto. `NAS100.fs` y toda la familia `ROW_FUTURES` están
prohibidos; un índice solo puede participar cuando Axi publique su variante
cash y su lote mínimo quepa en la exposición permitida.

Ese servidor demo no publicó símbolos individuales de Apple, Microsoft, Amazon,
Tesla o Nvidia durante la validación. Por ello, “bolsa” se cubre inicialmente
mediante índices. Se pueden agregar acciones únicamente cuando el servidor Axi
de la cuenta exponga sus nombres exactos.

Cada fila muestra:

- puntuación alcista y bajista independientes;
- acción analítica `BUY`, `SELL` o `HOLD`;
- fuerza y régimen de tendencia;
- calidad de datos y confianza técnica;
- retornos, volatilidad, ATR porcentual y distancias a estructura;
- confluencias y advertencias que explican la conclusión.
- patrones detectados, dirección, número de velas, fuerza e interpretación.

`SELL` describe presión bajista. No crea una venta en corto y nunca se considera
elegible para el motor de ejecución long-only. Una señal solo se vuelve `BUY`
cuando supera el umbral, tiene ventaja direccional suficiente y mantiene calidad
mínima. El monitor de Windows utiliza ahora este motor profesional.

Agregar más indicadores no demuestra una ventaja económica. Probar demasiadas
variantes sobre el mismo historial incrementa el riesgo de sobreajuste; se deben
mantener las divisiones de desarrollo, validación, walk-forward y fuera de muestra.

### Patrones de velas de la Fase 11

El detector reconoce sobre la última barra cerrada:

- Alcistas: envolvente, martillo, estrella de la mañana, pauta penetrante,
  marubozu, tres soldados blancos, harami, martillo invertido y suelo de pinzas.
- Bajistas: envolvente, martillo colgante, estrella de la tarde, cubierta de nube
  oscura, marubozu, tres soldados negros, harami, estrella fugaz y techo de pinzas.

Las reglas son numéricas y configurables en
`professional.candlestick_patterns`: proporción de cuerpo, relación entre mecha y
cuerpo, contexto previo, tolerancia ATR de pinzas, volumen y fuerza mínima. No se
usan capturas de pantalla ni reconocimiento visual para decidir.

Un patrón aporta solo la porción `candle_confirmation` de la puntuación. También
debe coincidir con tendencia, momentum, ADX/DMI, temporalidad de una hora,
estructura, participación, spread, calidad y motor de riesgo. Un patrón
contradictorio reduce la ventaja direccional. Ningún patrón garantiza que la
siguiente vela mantendrá esa dirección.

El panel presenta primero una instrucción simple:

- **POSIBLE COMPRA DEMO**: revisar o dejar procesar al automático desbloqueado.
- **SESGO BAJISTA**: no abrir compra; los cortos continúan prohibidos.
- **NO OPERAR**: esperar otra vela cerrada sin forzar una entrada.

## Configurar Axi MT5 demo y notificaciones

Esta integración es únicamente para **Axi MT5 Demo**. Una cuenta Axi MT5 puede
ofrecer Forex y CFD; estos instrumentos no son criptomonedas spot. Por esa razón
el motor de ejecución y riesgo spot existente no se reutiliza para enviar órdenes.

1. Cree una cuenta MT5 demo desde Axi.
2. Instale Axi MetaTrader 5 para Windows.
3. Abra MT5 e inicie sesión en la cuenta demo.
4. Confirme dentro de MT5 que el servidor seleccionado contiene `Demo`.
5. Mantenga el terminal abierto.
6. Configure el nombre exacto del instrumento mostrado por Axi en Market Watch.

Luego edite `config/default_settings.yaml`:

```yaml
mt5:
  enabled: true
  read_only: true
  require_demo: true
  demo_execution_enabled: false
  allow_real_trading: false
  terminal_path: C:/ruta/a/Axi MetaTrader 5/terminal64.exe
  symbol: BTCUSD
  demo_operating_capital: 50000
  poll_seconds: 60

notifications:
  enabled: true
  minimum_buy_score: 75
  cooldown_minutes: 15
  telegram_enabled: true
  telegram_api_base: https://api.telegram.org
  telegram_timeout_seconds: 10
  telegram_max_attempts: 5
  telegram_heartbeat_minutes: 60
  review_url: http://127.0.0.1:8501/?section=MT5%20Demo
```

`terminal_path` puede dejarse vacío si el paquete oficial encuentra el terminal.
`demo_operating_capital: 50000` limita el dimensionamiento al capital de la prueba
técnica. El riesgo máximo inicial es USD 250, la exposición nocional máxima es
USD 12,500 y el límite diario es USD 1,000.
Si el lote mínimo del instrumento no cabe en esos límites, la orden se bloquea y
se informa el capital aproximado necesario. Nunca se aumenta el riesgo para hacerla
viable.

La autorización automática dura 7 días. Al caducar, el worker permanece en
línea pero no puede abrir otra compra; registra `AUTHORIZATION_EXPIRED`, envía un
aviso Telegram único y exige escribir nuevamente la frase manual. Si el candidato
mejor puntuado queda bloqueado por tamaño mínimo, el controlador continúa con el
siguiente candidato BUY válido de esa misma vela.

No escriba el usuario o contraseña de MT5 en YAML, `.env`, SQLite ni logs: el
programa usa la sesión que ya está abierta en el terminal.

Abra primero la aplicación con `start_windows.bat`. En otra ventana ejecute
`start_notifications_windows.bat`. El monitor consulta velas de 15 minutos y una
hora, guarda la señal y muestra una alerta solo cuando es `BUY`, supera el umbral
y no está en cooldown.

El botón **Revisar compra** abre exclusivamente la interfaz local. No compra,
no evita el motor de riesgo y no convierte la cuenta demo en real. Si Streamlit
no está ejecutándose, el enlace local no podrá abrir la revisión.

Las notificaciones de Windows funcionan mientras Windows, MT5 y el monitor están
activos. Los avisos Telegram descritos a continuación sí llegan al teléfono, pero
ningún aviso puede salir si la computadora está apagada, suspendida o sin Internet.

## Configurar notificaciones Telegram

Telegram se utiliza únicamente para avisos informativos. No recibe comandos de
compra o venta y nunca puede saltarse el motor de riesgo.

1. Instale Telegram en el teléfono.
2. Abra el bot oficial `@BotFather`, ejecute `/newbot` y copie el token entregado.
3. Abra su nuevo bot y pulse **Start**.
4. Inicie Local Trading Assistant y entre en **Configuración**.
5. Pegue el token en **Token entregado por @BotFather** y pulse
   **Guardar token seguro**.
6. Pulse **Detectar mi chat**.
7. Pulse **Enviar notificación de prueba** y confirme que llega al teléfono.

No escriba el token en YAML, `.env`, SQLite, capturas de pantalla ni mensajes de
soporte. La interfaz lo entrega directamente a Windows Credential Manager y solo
muestra una versión enmascarada. La única conexión adicional permitida es
`https://api.telegram.org`.

Los avisos móviles incluyen:

- compra demo abierta con símbolo, volumen, entrada, stop, objetivo y riesgo;
- stop protector elevado y avance aproximado en unidades `R`;
- cierre confirmado con resultado neto consultado en el historial de MT5;
- operación bloqueada, límite diario, error o ayuda humana requerida;
- un heartbeat periódico cuando no existe un evento operativo.

Cada aviso se guarda primero en `mobile_notifications`. Si Telegram no responde,
queda `PENDING` y se reintenta con espera creciente hasta el máximo configurado.
El token nunca se guarda en esa tabla. Las notificaciones no contienen usuario,
número de cuenta ni contraseña de MT5.

## Utilizar ejecución asistida Axi MT5 demo

No habilite esta función mientras el terminal tenga una cuenta real iniciada.
Cambie primero MT5 a una cuenta **demo** y compruebe el servidor visible. El
conector consulta `trade_mode` y rechaza cualquier cuenta que no sea demo antes
de permitir una propuesta.

Después de validar observación y notificaciones, habilite:

```yaml
mt5:
  enabled: true
  require_demo: true
  demo_execution_enabled: true
  allow_real_trading: false
```

En **MT5 Demo**:

1. Compruebe la conexión y el símbolo.
2. Prepare una posible compra.
3. Revise volumen, exposición nocional, margen, entrada, stop, objetivo y riesgo.
4. Escriba `CONFIRMAR MT5 DEMO <id>`.
5. Confirme la orden demo.

Antes del envío se consultan nuevamente cuenta, precio, spread, posiciones,
restricciones, pérdida del stop y margen. Si algo cambia, la propuesta pasa a
`STALE` y se debe crear otra. `order_check` debe aprobar la solicitud antes de
`order_send`. El envío incluye stop loss y take profit; solo se admite `BUY`,
una posición y exposición nocional máxima del 25% de la equity.

Ante una excepción después de `order_send`, la orden queda `UNKNOWN`, se bloquean
nuevos envíos y no se reintenta. Use el ticket para reconciliar. La parada de
emergencia bloquea entradas nuevas, pero no cierra automáticamente una posición:
revise y gestione cualquier posición abierta directamente en MT5.

Esta fase no se ha conectado a su terminal porque actualmente tiene iniciada una
cuenta real. No cambie `allow_real_trading`: el modelo de configuración solo
acepta `false`.

## Utilizar backtesting

Abra la sección **Backtesting**, elija símbolo, temporalidad, fechas y origen:

- **Exchange** descarga velas públicas cerradas mediante CCXT.
- **CSV** acepta `timestamp,open,high,low,close,volume`. Para 15 minutos, la
  confirmación de una hora se genera por remuestreo OHLCV.

Puede cambiar capital, comisión, deslizamiento y umbrales de señal. La opción
walk-forward evalúa parámetros fijos en ventanas futuras; no optimiza utilizando
el periodo fuera de muestra. Cada ejecución y sus periodos se guardan localmente.

Las operaciones simuladas del backtest no son paper trading: no permanecen
abiertas, no consultan bid/ask y no representan órdenes enviables.

## Utilizar paper trading

El modo predeterminado es **Paper trading**. La sección **Operaciones** muestra
capital, saldo disponible, propuesta de entrada, posición abierta e historial.
Una entrada solo se habilita cuando la señal es `BUY` y el motor de riesgo aprueba
capital, stop, mínimos, precisión, spread, cooldown y límites diarios.

La simulación usa `ask` para compras y `bid` para ventas cuando están disponibles.
Antes de confirmar se muestran cantidad, stop, objetivo, riesgo, comisión,
deslizamiento y saldo restante. No aumentará el riesgo para alcanzar el mínimo de
una orden; mostrará:

```text
NO OPERAR: el capital disponible no permite una operación segura.
```

La parada de emergencia bloquea entradas y cierra la posición paper al actualizar.
El reinicio requiere escribir `REINICIAR CUENTA PAPER`. Tras tres pérdidas, la
reactivación requiere `REACTIVAR PAPER TRADING`.

## Utilizar sandbox/testnet

Sandbox permanece desactivado por defecto. Cree una API en el testnet del exchange
configurado, sin permisos de retiro. En la sección **Sandbox**, guarde la API key y
el secret de prueba; se almacenan en Windows Credential Manager.

Después cambie en `config/default_settings.yaml`:

```yaml
sandbox:
  enabled: true
```

Reinicie la aplicación. Primero consulte el balance y ejecute reconciliación. Para
enviar una orden limitada debe escribir `CONFIRMAR ORDEN SANDBOX`. El valor máximo
inicial es $25 de moneda cotizada.

CCXT activa sandbox inmediatamente después de construir el cliente y antes de
cualquier llamada. Use únicamente claves creadas por el testnet: las claves de
producción y prueba no son intercambiables.

Si se pierde la conexión después de enviar, la orden queda `UNKNOWN`, el motor se
detiene y no vuelve a enviarla. Debe comprobar el testnet y reconciliar. Cuando
exista duda sobre el estado de una orden, no envíe otra orden.

## Utilizar modo asistido

Además de sandbox, habilite:

```yaml
assisted:
  enabled: true
```

Reinicie y abra **Asistido**. El flujo obligatorio es:

1. Analizar velas del sandbox.
2. Preparar una propuesta.
3. Revisar entrada, cantidad, stop, take profit, riesgo, comisión y saldo restante.
4. Escribir la frase completa `CONFIRMAR PROPUESTA <id>`.
5. Confirmar el envío.

Antes de enviar se vuelven a consultar balance, ticker, spread, mínimos y
precisión. Si el precio cambia más de 0.5%, el saldo cambia, la propuesta caduca o
el plan de riesgo deja de coincidir, se marca `STALE` o `BLOCKED` y no se envía.

El stop loss y take profit quedan definidos y auditados en la propuesta. La
confirmación de Fase 5 envía la entrada limitada al sandbox; no significa que las
órdenes protectoras remotas ya existan. Compruebe primero el estado final de la
entrada. Producción continúa sin implementación.

## Utilizar modo automático

El modo automático está bloqueado inicialmente. El evaluador exige:

- Al menos 30 días de paper trading.
- Al menos 100 operaciones paper cerradas.
- Resultado neto y expectativa positivos después de costes.
- Drawdown dentro del límite configurado.
- Ninguna emergencia, bloqueo u orden `UNKNOWN`.
- Pruebas marcadas como aprobadas.
- Evidencia local de una orden sandbox ejecutada y otra cancelada.

Solo después de cumplirlo puede cambiar deliberadamente:

```yaml
live_trading: true

sandbox:
  enabled: true

assisted:
  enabled: true

automatic:
  enabled: true
  tests_approved: true
```

En **Automático**, revise nuevamente todos los criterios y escriba:

```text
DESBLOQUEAR MODO AUTOMATICO
```

Aunque el gate se llama `LIVE_TRADING`, esta versión no posee cliente de
producción: el destino continúa siendo exclusivamente sandbox. Cada ciclo se
inicia explícitamente en la aplicación local; no hay daemon ni proceso oculto en
segundo plano. El ciclo analiza el testnet, pasa por el motor de riesgo, prepara
una propuesta y puede confirmarla sin una segunda frase mientras el desbloqueo
global siga vigente. El desbloqueo caduca después de 15 minutos de forma
predeterminada y cada ciclo respeta un período mínimo de espera configurable.

Igual que en el modo asistido, la Fase 6 solo envía la entrada limitada al
sandbox. El stop loss y el take profit quedan definidos y auditados, pero todavía
no se crean como órdenes protectoras remotas. Por ello, esta fase no está
preparada para producción aunque todos los criterios aparezcan aprobados.

La emergencia bloquea el controlador antes de intentar cancelaciones. Para
recuperar, primero reconcilie y reanude sandbox; luego escriba
`RESTABLECER MODO AUTOMATICO` y realice un nuevo desbloqueo completo.

## Claves y seguridad

Las claves sandbox y el token Telegram se guardan con Python Keyring, usando una API independiente con
permisos mínimos de consulta y trading. Nunca se solicitan permisos de retiro y
los secretos no se guardan en SQLite, YAML, `.env` o logs. `.env` está ignorado y
`.env.example` no contiene secretos.

No hay telemetría, analítica, seguimiento, servicios de IA en la nube ni subida
automática de archivos. Streamlit tiene desactivada la recopilación de estadísticas.
Si Telegram está habilitado, únicamente se envía el texto operativo del aviso al
API oficial; nunca se envían claves ni archivos.

## Detener y respaldar

Detenga la aplicación con `Ctrl+C` en la consola. En paper trading puede usar
**PARADA DE EMERGENCIA** para bloquear entradas y cerrar la posición simulada.
El botón **DETENER SANDBOX** bloquea nuevos envíos, pero no supone que una orden
remota ya abierta haya sido cancelada: consulte, reconcilie y cancele explícitamente.
La ejecución de producción no existe todavía.

Con la aplicación cerrada, respalde el archivo
`data/local_trading_assistant.db`. Copiar una base abierta puede producir un
respaldo inconsistente. Las credenciales no forman parte de ese archivo; pertenecen
al administrador seguro de Windows.

## Riesgos y estado final

Indicadores basados en datos históricos sufren señales falsas, retrasos, fallos de
red, deslizamiento y cambios de régimen. Los backtests separan desarrollo,
validación y fuera de muestra, pero aun así no constituyen una garantía.

La aplicación recomienda no considerar producción hasta acumular al menos 30 días
de paper trading, 100 operaciones simuladas, resultado y expectativa positivos
después de costes, drawdown dentro del límite, cero errores críticos pendientes,
pruebas automáticas aprobadas y una prueba completa en sandbox. Cumplir estos
criterios reduce errores técnicos; no garantiza ganancias.

No se debe avanzar de fase mientras fallen las pruebas de la fase actual.

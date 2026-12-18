# pe-conciliador-ops

Herramienta de automatización en **Python + SQLite** para operaciones y finanzas en Perú. Lee movimientos desde CSV, los normaliza, los audita (duplicados, montos inconsistentes, formatos inválidos, redondeos y tipo de cambio), guarda todo en SQLite con trazabilidad por corrida y exporta un reporte de hallazgos a CSV y JSON.

Solo usa la biblioteca estándar de Python. `pytest` es la única dependencia, y solo para desarrollo.

> **Datos sintéticos.** Todas las empresas, RUC y DNI de `data/` son inventados. Los RUC se generan con dígito verificador válido solo para que las filas "limpias" pasen la validación. No corresponden a contribuyentes reales.

## Instalación (Windows / PowerShell)

Requiere Python 3.10 o superior.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Si PowerShell bloquea `Activate.ps1`, ejecute una vez `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, o llame directamente a `.venv\Scripts\python.exe`.

La instalación editable (`pip install -e`) es lo que hace que `python -m pe_conciliador` encuentre el paquete en `src/`. Alternativa sin instalar (menos recomendada): `$env:PYTHONPATH = "src"` en la sesión actual.

## Comandos

Ejecute todo desde la raíz del proyecto (las rutas por defecto son relativas).

```powershell
python -m pe_conciliador generar-datos        # regenera data/*.csv (determinista)
python -m pe_conciliador ejecutar             # carga, audita, guarda en SQLite y exporta a output/
python -m pe_conciliador resumen              # resumen de la última corrida
python -m pe_conciliador exportar --formato json
python -m pytest                              # pruebas
```

Opciones útiles de `ejecutar`:

| Opción | Descripción |
|---|---|
| `--movimientos`, `--referencia` | CSV de entrada (por defecto `data/...`) |
| `--db` | Ruta de la base (por defecto `./pe_conciliador.db` o la variable `PE_CONCILIADOR_DB`) |
| `--salida` | Carpeta del reporte (por defecto `output/`) |
| `--formato` | `csv`, `json`, `ambos` (defecto) o `ninguno` |
| `--separador` | `,` `;` o `tab`. Si se omite, se detecta |
| `--encoding` | Por defecto `utf-8-sig`. Para archivos de Excel antiguos: `cp1252` |
| `--forzar` | Crea una corrida nueva aunque los archivos no hayan cambiado |

`resumen --corrida 2 --contra 1` compara los hallazgos por regla entre dos corridas.

## Arquitectura

```text
CSV movimientos ─┐
                 ├─> cargar ─> normalizar ─> auditar ─> db (SQLite) ─> exportar (CSV/JSON)
CSV referencia ──┘    (BOM,      (fechas,     (reglas     (una           (output/)
 (TC + reglas)        ; , tab)    Decimal,     puras)      transacción)
                                  catálogos)
```

| Módulo | Responsabilidad |
|---|---|
| `config.py` | Catálogos, parámetros por defecto, rutas por defecto |
| `cargar.py` | Lectura robusta de CSV (BOM, `,` `;` tab, CRLF/LF), hash SHA-256 de archivos |
| `normalizar.py` | Fechas, montos (`Decimal`), moneda, RUC/DNI, serie-número, nombre de contraparte |
| `auditar.py` | Reglas de auditoría, cada una como función independiente |
| `db.py` | Esquema, guardado transaccional, consultas de resumen |
| `exportar.py` | Reporte de hallazgos a CSV (UTF-8 con BOM) y JSON |
| `pipeline.py` | Orquesta el flujo completo e implementa la idempotencia |
| `generar_datos.py` | Datos sintéticos reproducibles con errores sembrados |
| `sql/schema.sql`, `sql/resumenes.sql` | Esquema y consultas (dentro del paquete para viajar con la instalación) |

### Reglas de auditoría

Severidades: `alta`, `media`, `info`.

| Regla | Sev. | Qué detecta |
|---|---|---|
| `duplicado_exacto` | alta | Mismo tipo de comprobante, serie, número (sin ceros), contraparte normalizada, fecha, monto y moneda |
| `duplicado_posible` | media | Mismo comprobante y monto con fecha a ±3 días, o sin comprobante con igual fecha, monto y contraparte |
| `desdoblamiento` | info | Mismo comprobante con monto distinto (puede ser un pago parcial legítimo) |
| `monto_inconsistente` | alta | `monto` ≠ `cantidad × precio` (tolerancia S/ 0.05) |
| `signo_invertido` | media | Ingreso negativo o egreso positivo (no se evalúa en notas de crédito/débito) |
| `moneda_inconsistente` | media | Moneda PEN con `monto_pen` distinto de `monto` |
| `redondeo` | info | Diferencia ≤ tolerancia, en cantidad × precio o en la conversión por TC |
| `descuadre_tc` | alta | `monto USD × TC` difiere del `monto_pen` en más de la tolerancia |
| `tc_arrastrado` | info | Faltaba el TC de la fecha; se usó el del último día anterior (máx. 5 días) |
| `tc_faltante` | alta | No hay TC en los 5 días previos; no se inventa uno |
| `monto_pen_faltante` | media | Movimiento en USD sin `monto_pen` |
| `formato_fecha`, `formato_monto`, `formato_moneda`, `formato_tipo_mov`, `formato_contraparte` | alta/media | Valores que no se pueden interpretar con seguridad (un monto ambiguo como `1,234` no se adivina) |
| `ruc_invalido`, `doc_formato`, `tipo_doc_invalido` | alta/media | Documento incorrecto **según su tipo** (RUC con dígito verificador, DNI de 8 dígitos, etc.) |
| `comprobante_formato` | media | Serie-número ausente o mal formado (factura `F###`, boleta `B###`) |
| `doc_incoherente` | media | Factura a quien no tiene RUC; boleta desde S/ 700 sin documento del cliente |

**Duplicados: cómo se evita el falso positivo.**
- Si ambas filas traen `id_origen` y es distinto, el sistema de origen las distingue y no se marcan.
- Un ingreso y un egreso con el mismo comprobante se consideran reversa, no duplicado.
- Esto implica que un duplicado que reciba un `id_origen` nuevo en el ERP no se detecta. Es una decisión deliberada para el MVP: prioriza evitar falsos positivos.

**Tipos de documento** (`tipo_doc_contraparte`): `6` RUC, `1` DNI, `4` carné de extranjería, `7` pasaporte, `0` sin documento o no domiciliado (nunca se valida como RUC).

**Tipo de cambio.** Compra para ingresos y venta para egresos. Es una simplificación del MVP. Manda la fecha de emisión; si falta, se usa la fecha contable y se anota en el detalle. Los registros solo en PEN no se evalúan contra TC.

### Esquema SQLite

- `corridas`: una fila por ejecución, con hash SHA-256 de ambos archivos, versión de reglas y parámetros usados.
- `movimientos`: filas normalizadas (`corrida_id`, `linea_origen` únicos). Los importes se guardan como `TEXT` para conservar el `Decimal` exacto.
- `tipo_cambio`: la tabla de TC usada por la corrida.
- `hallazgos`: `corrida_id` y `movimiento_id` con clave foránea, `regla`, `severidad`, `clave`, `lineas_relacionadas`, `detalle`.

**Idempotencia.** `ejecutar` calcula el hash de los dos CSV. Si ya existe una corrida con los mismos hashes y la misma versión de reglas, no hace nada. Con `--forzar` crea una corrida nueva sin tocar las anteriores, y los resúmenes siempre se consultan por corrida. Cada corrida se guarda en una sola transacción: si algo falla, no queda nada a medias.

### Formato de los CSV de entrada

`movimientos_ejemplo.csv` (obligatorias: `fecha_emision`, `tipo_movimiento`, `moneda`, `monto`, `contraparte`):
`id_origen, fecha_emision, fecha_contable, tipo_movimiento (INGRESO|EGRESO), tipo_comprobante (00|01|03|07|08), serie_numero, tipo_doc_contraparte, doc_contraparte, contraparte, moneda (PEN|USD), cantidad, precio_unitario, monto, monto_pen, descripcion`.
Los egresos van con monto negativo.

`referencia_tc_reglas.csv`: columnas `tipo, clave, valor, valor2`. Las filas `TC` llevan fecha, compra y venta. Las filas `REGLA` sobrescriben parámetros (`tolerancia_redondeo`, `umbral_boleta_dni`, `max_dias_arrastre_tc`, `ventana_duplicado_dias`).

## Pruebas

```powershell
python -m pytest
```

Cada test trabaja en `tmp_path` (base de datos y salida propias) y el directorio de trabajo se redirige ahí. Una verificación de sesión comprueba que los tests no crearon ningún `.db` ni archivos en `output/` del proyecto.

## Límites del MVP

- Sin interfaz gráfica ni API.
- Solo PEN y USD.
- No consulta el padrón de SUNAT: valida formato y dígito verificador, no que el RUC exista.
- La convención de TC (compra/venta) está fija por tipo de movimiento.

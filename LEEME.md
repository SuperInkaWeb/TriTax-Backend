# TributIA Perú: agente de IA tributario con modelo propio

Agente de inteligencia artificial **con código propio y modelo propio**, especializado en el sistema tributario peruano.
Lee la información pública de SUNAT, responde citando las fuentes y funciona **en tu propia computadora o servidor**, sin pagar por uso a ninguna empresa de IA.

### En una frase
> **Le dimos al agente una lista de sitios confiables y un robot que los lee de forma ordenada y respetuosa. Luego convertimos ese contenido en una memoria que el agente consulta y cita en cada respuesta.**

- **Lista de sitios confiables:** `sitios.json` (SUNAT, El Peruano, Congreso, Tribunal Fiscal, SBS) y tus propios PDFs en `datos/documentos/`.
- **Robot ordenado y respetuoso:** respeta robots.txt, va despacio, no entra a zonas con clave, filtra los temas tributarios y se identifica como robot.
- **Memoria que consulta y cita:** el índice de fragmentos; cada respuesta muestra sus fuentes con enlace.

---

## 1. Cómo está construido

```
 Páginas públicas de SUNAT
          │  (Paso 1: Scrapy las lee respetando robots.txt)
          ▼
 datos/sunat_paginas.jsonl
          │  (Paso 2: se cortan en fragmentos y se indexan)
          ▼
 datos/indice.json  ◄─── el BUSCADOR del agente (su "memoria")
          │
 Pregunta del usuario ──► BACKEND (FastAPI) ──► MODELO PROPIO "tributia"
   (FRONTEND / chat)        · busca fragmentos     (Qwen3 abierto, adaptado,
          ▲                 · usa herramientas      corriendo en Ollama)
          └──── respuesta en tiempo real + fuentes ◄┘
```

| Pieza | Tecnología | Costo |
|---|---|---|
| Modelo base | **Qwen3** de Alibaba, licencia **Apache 2.0** (permite uso comercial, modificar y vender) | Gratis |
| Motor del modelo | **Ollama** (corre el modelo en tu equipo) | Gratis |
| Recolección de datos | **Scrapy** | Gratis |
| Backend | **Python + FastAPI** | Gratis |
| Frontend | **HTML + CSS + JavaScript** | Gratis |
| Reentrenamiento (etapa 2) | **Unsloth en Google Colab** (GPU T4 gratuita) | Gratis |

### ¿Por qué Qwen3 y no Llama?
Qwen3 usa la licencia Apache 2.0: puedes comercializar el producto sin pagar regalías ni pedir permisos. Solo debes conservar el aviso de licencia (ya incluido en el archivo `NOTICE` y en los Términos). Llama usa una licencia propia de Meta, con más condiciones. Qwen además funciona muy bien en español.

---

## 2. Requisitos

- Computadora con **16 GB de RAM** (con 8 GB, usa `qwen3:4b`: cambia la línea `FROM` en `modelo/Modelfile` y `MODELO_RESPALDO` en `.env`).
- Unos **10 GB libres** en disco.
- **Python**: https://www.python.org/downloads/ (en Windows marca **"Add Python to PATH"**).
- **Ollama**: https://ollama.com/download

---

## 3. Puesta en marcha (paso a paso)

### Paso A: Configura tu empresa
1. Descomprime el proyecto, por ejemplo en `Documentos/agente-tributario`.
2. Ejecuta `iniciar_windows.bat` (Windows) o `bash iniciar_mac_linux.sh` (Mac/Linux).
   La primera vez crea el archivo `.env` y lo abre: completa el nombre de tu producto, la razón social, el RUC y el correo. Guarda y cierra.

### Paso B: Recolecta la información de las fuentes oficiales
El recolector lee los sitios configurados en **`sitios.json`**:

| Sitio | Límite de páginas | Filtro |
|---|---|---|
| SUNAT (www, orientación, emprender) | 300 | Todo |
| El Peruano (diario y normas legales) | 150 | Solo temas tributarios |
| Congreso de la República | 120 | Solo temas tributarios |
| Congreso en gob.pe | 60 | Solo temas tributarios |
| Tribunal Fiscal (MEF) | 150 | Solo temas tributarios |
| SBS | 100 | Todo |

Para agregar o quitar sitios, o cambiar límites, edita `sitios.json` (ábrelo con un editor de texto).

- **Windows:** doble clic en `recolectar_windows.bat`
- **Mac/Linux:** `bash iniciar_mac_linux.sh recolectar`

Va **despacio a propósito** (2 segundos entre páginas de un mismo sitio) para no sobrecargar los servidores. Lee varios sitios a la vez. Puede tardar entre 20 y 60 minutos. Si lo detienes, lo ya descargado queda guardado en caché.

### Paso C: Enciende el agente
Ejecuta otra vez `iniciar_windows.bat` (o `bash iniciar_mac_linux.sh`).
- La primera vez descarga el modelo Qwen3 (unos 5 GB) y crea **tu modelo propio "tributia"**.
- Se abre **http://localhost:8000**: acepta los términos y empieza a preguntar.

> Con un procesador normal, cada respuesta puede tardar de 10 a 60 segundos. Con tarjeta gráfica NVIDIA es mucho más rápido.

---

## 4. Qué sabe hacer el agente

- Responde con base en los documentos de SUNAT recolectados y **cita sus fuentes** con enlaces.
- **Herramientas exactas** (no calcula "de memoria"):
  - `calcular_igv`: IGV con o sin IGV incluido (18% = 16% IGV + 2% IPM).
  - `valor_uit`: UIT 2026 = S/ 5 500 (D.S. N.° 301-2025-EF) y conversiones de UIT a soles.
  - `calculadora`: operaciones matemáticas.
  - `buscar_sunat`: busca de nuevo con otras palabras si le falta información.
- Oculta su razonamiento interno y muestra la respuesta en tiempo real.
- Dice "no sé" en lugar de inventar, y nunca pide la Clave SOL.

---

## 5. Tu "modelo propio": las dos etapas

### Etapa 1 (ya incluida): modelo adaptado
`modelo/Modelfile` toma Qwen3 y le da **identidad, reglas y parámetros propios**. Ollama lo registra con el nombre `tributia`. Junto con el buscador y las herramientas, esta es tu tecnología propia.

### Etapa 2: modelo reentrenado (fine-tuning) con datos tributarios
1. Elige el **modelo maestro**, que genera los ejemplos. Por defecto es tu Qwen3 local; para mejores datos, usa un modelo abierto más grande cuya **licencia permita entrenar otros modelos** (Qwen3 grande con Apache 2.0, o DeepSeek-R1 con MIT), configurando `MAESTRO_URL`, `MAESTRO_MODELO` y `MAESTRO_API_KEY` en el `.env`.
   **Claude no puede ser el maestro:** los términos de Anthropic prohíben usar sus respuestas para entrenar otros modelos sin permiso escrito, y el script lo bloquea. Claude sí puede responder a los usuarios y ayudar a desarrollar.
   Genera los ejemplos de entrenamiento:
   `python modelo/generar_dataset.py --cantidad 300`
   Se crea `modelo/dataset_tributario.jsonl`.
2. **Un contador revisa** el archivo: corrige respuestas y cambia `"revisado": false` a `true` en las correctas. **Este paso es el más importante.**
3. Abre `modelo/entrenar_en_colab.ipynb` en https://colab.research.google.com (Archivo → Subir cuaderno), activa la **GPU T4** y ejecuta las celdas en orden. Al final descargas tu modelo en formato `.gguf`.
4. Sigue las instrucciones de la última celda para cargarlo en Ollama como `tributia`.

> El reentrenamiento mejora el estilo, el vocabulario y la obediencia a las reglas. Los **datos actualizados** (normas nuevas, cronogramas) siguen viniendo del buscador: repite el Paso B cada mes.

---

## 6. Publicarlo en la nube con Claude como cerebro (Render)

En la nube, el agente puede usar **Claude** (Anthropic) para redactar las respuestas, a través de su API (pago por uso). Todo lo demás es tuyo: interfaz, memoria de fuentes oficiales, citas, herramientas y términos.
**Claude solo responde:** sus respuestas no se usan para entrenar a `tributia`, porque los términos de Anthropic lo prohíben sin permiso escrito.

1. **Clave de la API de Claude:** en https://console.anthropic.com crea una clave (API key). Define un **límite de gasto mensual** en la consola. Nunca pegues la clave en un chat ni la subas a GitHub.
2. **Render:** en https://render.com conecta tu GitHub y elige **New → Blueprint → tributia-peru**. Render lee `render.yaml`.
3. Completa en Render las variables secretas:
   - `ANTHROPIC_API_KEY`: tu clave de Claude.
   - `CLAVE_ACCESO`: una clave para entrar a la página (sin ella, cualquiera con el enlace consumiría tu saldo).
   - `EMPRESA`, `RUC_EMPRESA` y `CORREO_CONTACTO`: los datos de tu empresa.
4. Presiona **Apply / Deploy**. Al terminar, Render te da una dirección `https://tributia-peru.onrender.com`. El navegador pedirá usuario (cualquiera) y la clave de acceso.

Notas:
- El plan gratuito de Render se "duerme" sin uso y tarda unos segundos en despertar.
- Los reportes de error (`datos/reportes.jsonl`) no se conservan en el plan gratuito: el disco se borra en cada reinicio.
- Cada IP puede hacer hasta `LIMITE_CONSULTAS_HORA` consultas por hora (30 por defecto).
- En tu Mac todo sigue igual: sin `PROVEEDOR=claude`, el agente usa tu modelo propio `tributia`.
- Los Términos cambian solos para informar que las consultas se procesan con Claude (Anthropic) y que hay transferencia internacional de datos: revísalos con un abogado.

---

## 7. Cuentas, especialistas y comparación con el modelo propio

En la nube, TributIA tiene **cuentas con tres roles**:

| Rol | Qué puede hacer |
|---|---|
| Administrador | Todo lo del especialista, más crear cuentas, cambiar roles, desactivar cuentas y descargar los datos para reentrenar |
| Especialista | Subir fuentes (enlaces y archivos), evaluar respuestas, ver el avance del modelo y los reportes de usuarios |
| Usuario | Usar el chat |

**Panel del especialista** (`/panel.html`):
- **Fuentes:** agrega un enlace (página o PDF público) o sube un archivo (PDF, Word .docx, TXT, MD, HTML). Entra al instante a la memoria y se cita con el tipo de fuente que elijas.
- **Evaluar respuestas:** cada consulta se responde con **Claude** (lo que ve el usuario) y, en segundo plano, con el **modelo propio**. El especialista ve "Respuesta A" y "Respuesta B" sin saber cuál es cuál, califica cada una y elige la mejor. Al guardar se revela.
- **Avance del modelo:** puntaje del modelo propio frente a Claude, **por versión**. Cada vez que reentrenes el modelo cambia `MODELO_PROPIO_VERSION` y verás si mejoró.
- **Datos para reentrenar:** descarga `ejemplos_validados.jsonl`, con las correcciones de los especialistas y las respuestas del modelo propio calificadas como correctas. **Nunca incluye respuestas de Claude**, porque los términos de Anthropic lo prohíben sin permiso escrito.

**Servicios que usa (planes gratuitos):**
- **Neon** (o Supabase): base de datos PostgreSQL (cuentas, fuentes, consultas, evaluaciones). Variable `DATABASE_URL`: en Neon, **Connect** con la opción **Connection pooling** activada; en Supabase, **Connect → Session pooler**. El plan gratuito de Neon da 0,5 GB: alcanza para miles de consultas y decenas de documentos.
- **Tu Mac + ngrok**: el modelo propio que se compara es tu `tributia` real (el del inicio), que responde desde tu Mac con Ollama. La nube le envía la misma pregunta a través de un túnel cifrado (ngrok, gratis) y de `modelo/puente_modelo.py`, que exige una clave secreta. Mientras tu Mac esté apagada, la nube sigue funcionando con Claude; esas consultas simplemente quedan sin respuesta del modelo propio.

**Encender la comparación en tu Mac** (cada vez que quieras que se acumulen comparaciones):
1. Abre Ollama.
2. Terminal 1: `cd ~/Documents/agente-tributario && source .venv/bin/activate && python modelo/puente_modelo.py`
3. Terminal 2: `ngrok http --url=<tu-dominio>.ngrok-free.app 8090`

**Configuración una sola vez:**
- En tu `.env`: `CLAVE_PUENTE=<clave larga>` (genérala con `python -c "import secrets; print(secrets.token_urlsafe(32))"`).
- En ngrok.com: crea una cuenta gratuita, instala ngrok (`brew install ngrok`), conecta tu cuenta (`ngrok config add-authtoken …`) y copia tu **dominio estático gratuito**.
- En Render → Environment: `MODELO_PROPIO_URL=https://<tu-dominio>.ngrok-free.app/v1`, `MODELO_PROPIO_NOMBRE=tributia`, `MODELO_PROPIO_VERSION=tributia-v0` y `MODELO_PROPIO_API_KEY=<la misma CLAVE_PUENTE>`.
- Cada vez que reentrenes el modelo, cambia `MODELO_PROPIO_VERSION` (tributia-v1, v2…) y el tablero mostrará si mejoró.

(También se puede usar cualquier servicio compatible con OpenAI, por ejemplo Groq con Qwen3, pero entonces no se mide tu modelo propio.)

**Primera vez:** al abrir la página aparece "Crear la cuenta de administrador". Pide la `CLAVE_ACCESO` configurada en Render una sola vez. Después, desde el panel, crea las cuentas de especialistas y usuarios: el sistema genera un enlace de activación (vence en 72 horas) para que cada persona elija su contraseña.

Sin `DATABASE_URL` (por ejemplo, en tu Mac), los datos se guardan en el archivo `datos/tributia.db`.

---

## 8. Para comercializarlo

**Ya incluido:**
- **Términos y Condiciones + Política de Privacidad** (`frontend/terminos.html`). Declaran que es una *tecnología basada en un agente de IA, construida sobre un modelo de código abierto adaptado y mejorado*, que no es SUNAT y que no es asesoría profesional. También mencionan la Ley 29733 y los derechos ARCO.
- Ventana de **aceptación obligatoria** de los términos antes de usar el chat.
- Archivo `NOTICE` con las licencias de terceros.

**Pendiente antes de vender:**
1. **Revisión legal**: los términos son una **plantilla**. Un abogado debe completar los campos entre corchetes y validarlos.
2. Registrar tu marca en **INDECOPI**. No uses el logo ni los colores de SUNAT, ni nombres que confundan.
3. Si guardas datos de usuarios, inscribe el banco de datos ante la Autoridad Nacional de Protección de Datos Personales.
4. Revisar las condiciones de uso del portal de SUNAT sobre la reutilización de su contenido.
5. Para publicarlo en internet: un servidor con GPU (por ejemplo un VPS con NVIDIA), inicio de sesión de usuarios, pagos y límites de uso. Ese es el siguiente paso de desarrollo.

---

## 9. Mapa del código

```
agente-tributario/
├── config.py               ← configuración central (lee el .env)
├── paso1_recolectar.py     ← Scrapy: lee SUNAT
├── paso2_indexar.py        ← crea el índice de búsqueda
├── recolector/
│   ├── spider_sunat.py     ← reglas de qué páginas visitar
│   └── extraer.py          ← limpia HTML y PDF
├── backend/
│   ├── main.py             ← servidor web (API + página)
│   ├── agente.py           ← ciclo del agente: buscar → pensar → herramientas → responder
│   ├── buscador.py         ← buscador BM25 (la memoria)
│   └── herramientas.py     ← IGV, UIT, calculadora, búsqueda
├── frontend/
│   ├── index.html · styles.css · app.js   ← chat
│   └── terminos.html       ← Términos y Condiciones
├── modelo/
│   ├── Modelfile           ← tu modelo propio "tributia" (etapa 1)
│   ├── generar_dataset.py  ← datos para reentrenar (etapa 2)
│   └── entrenar_en_colab.ipynb ← reentrenamiento gratis (etapa 2)
├── datos/                  ← páginas e índice (se generan)
├── NOTICE                  ← licencias de terceros
└── .env.ejemplo            ← plantilla de configuración
```

## 10. Problemas frecuentes

| Problema | Solución |
|---|---|
| "No se pudo conectar con el modelo" | Abre la aplicación Ollama y vuelve a iniciar. |
| "El modelo no está instalado" | En una terminal: `ollama pull qwen3:8b` |
| "Sin documentos: ejecuta paso1 y paso2" | Ejecuta `recolectar_windows.bat` (Paso B). |
| La recolección guarda pocas páginas | Algunas secciones de SUNAT usan JavaScript o bloquean robots. Sube `PROFUNDIDAD_MAX` o agrega URLs en `SITIOS_INICIALES`. |
| Respuestas muy lentas | Usa `qwen3:4b`, o una PC con tarjeta gráfica NVIDIA. |
| Revisar qué encuentra el buscador | Abre `http://localhost:8000/api/buscar?q=nuevo rus` |

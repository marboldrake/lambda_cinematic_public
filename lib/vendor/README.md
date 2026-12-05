# three.js vendorizado

- Archivo: `three.module.js`
- Versión: **r160** (`const REVISION = '160'`, build de 2023)
- Origen: <https://unpkg.com/three@0.160.0/build/three.module.js>
- Licencia: **MIT** (cabecera `@license Copyright 2010-2023 Three.js Authors`)

Se guarda en el repositorio para que el render no dependa de la red ni de un CDN
externo en tiempo de ejecución. Para actualizar: descargar la nueva build, sustituir
el archivo y comprobar que `templates/index.html` sigue cargando la escena
(`python -m pytest` no cubre el render; usa una producción corta).

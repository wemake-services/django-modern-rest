const app = document.getElementById('redoc-app');
const schema = document.getElementById('redoc-schema');
const moduleUrl = document.getElementById('redoc-init').dataset.module;
const { init } = await import(new URL(moduleUrl, document.baseURI).href);

init(JSON.parse(schema.textContent), {}, app);

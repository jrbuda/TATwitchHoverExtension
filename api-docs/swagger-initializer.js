/* Swagger UI is intentionally read-only: the API rejects this docs origin
   with a CORS error, so live "Try it out" would only show red failures. */
window.onload = function () {
  window.ui = SwaggerUIBundle({
    url: './openapi.yaml',
    dom_id: '#swagger-ui',
    deepLinking: true,
    docExpansion: 'list',
    defaultModelsExpandDepth: 1,
    displayRequestDuration: true,
    filter: true,
    tryItOutEnabled: false,
    supportedSubmitMethods: [],
    presets: [
      SwaggerUIBundle.presets.apis,
      SwaggerUIStandalonePreset
    ],
    layout: 'BaseLayout'
  });
};

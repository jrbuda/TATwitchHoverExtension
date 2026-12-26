/* Swagger UI is intentionally read-only: the API rejects this docs origin
   with a CORS error, so live "Try it out" would only show red failures. */
window.onload = function () {
  var interactive = /[?&]try=1(?:&|$)/.test(location.search);
  window.ui = SwaggerUIBundle({
    url: './openapi.yaml?v=2',
    dom_id: '#swagger-ui',
    deepLinking: true,
    docExpansion: 'list',
    defaultModelsExpandDepth: 1,
    displayRequestDuration: true,
    filter: true,
    tryItOutEnabled: interactive,
    supportedSubmitMethods: interactive ? ['get'] : [],
    presets: [
      SwaggerUIBundle.presets.apis,
      SwaggerUIStandalonePreset
    ],
    layout: 'BaseLayout'
  });
};

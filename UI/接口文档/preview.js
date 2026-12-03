/* 离线浏览器使用设计契约，本地 Java 服务的 Swagger UI 负责在线调试。 */
const contractSelector = document.getElementById("contract");
function showContract() {
  SwaggerUIBundle({
    spec: window.neighborhoodContracts[contractSelector.value],
    dom_id: "#swagger-ui",
    presets: [SwaggerUIBundle.presets.apis],
    deepLinking: false,
    docExpansion: "list",
    defaultModelsExpandDepth: -1,
    filter: true,
    validatorUrl: null,
    supportedSubmitMethods: [],
    persistAuthorization: false
  });
}
contractSelector.addEventListener("change", showContract);
showContract();

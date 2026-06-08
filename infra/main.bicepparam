using './main.bicep'

param namePrefix = 'mcpci'
param environment = 'dev'
param minReplicas = 1
param maxReplicas = 3
param cpu = '0.5'
param memory = '1Gi'
param sandboxTimeoutSeconds = 30
param enableKernel = true
// Leave empty for the first `azd up`; CI then sets it to the published image.
param image = ''

// ---- APIM AI Gateway (opt-in) ----
// Set to true to deploy Azure API Management in front of the Container App.
// When true, the APIM gateway becomes the canonical client-facing URL and
// the container rejects any request without the shared X-Backend-Auth header.
param deployApim = false
param apimSku = 'Consumption'
param apimPublisherEmail = 'admin@example.com'
param apimPublisherName = 'MCP Code Interpreter'
// Leave empty to auto-generate a deterministic per-resource-group secret.
// Override with a Key Vault reference (`getSecret`) for production.
param backendAuthToken = ''

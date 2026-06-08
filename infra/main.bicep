@description('Short, lowercase alphanumeric token used to build unique resource names.')
@minLength(3)
@maxLength(12)
param namePrefix string = 'mcpci'

@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Container image to deploy. Override after the first push from CI.')
param image string = ''

@description('Tag applied to every resource.')
param environment string = 'dev'

@description('Minimum container replicas. Set to 1 for warm kernels, 0 to scale to zero.')
@minValue(0)
@maxValue(10)
param minReplicas int = 1

@description('Maximum container replicas.')
@minValue(1)
@maxValue(30)
param maxReplicas int = 3

@description('vCPU per replica.')
param cpu string = '0.5'

@description('Memory per replica (e.g. 1Gi).')
param memory string = '1Gi'

@description('Per-call wall-clock timeout in seconds for the stateless sandbox.')
@minValue(5)
@maxValue(300)
param sandboxTimeoutSeconds int = 30

@description('Whether the stateful kernel tool is enabled.')
param enableKernel bool = true

@description('Deploy Azure API Management in front of the Container App as the AI Gateway.')
param deployApim bool = false

@allowed([
  'Consumption'
  'Developer'
  'BasicV2'
  'StandardV2'
])
@description('APIM SKU. Only used when deployApim is true. Consumption is serverless and cheapest.')
param apimSku string = 'Consumption'

@description('Publisher e-mail shown in the APIM developer portal.')
param apimPublisherEmail string = 'admin@example.com'

@description('Publisher display name shown in the APIM developer portal.')
param apimPublisherName string = 'MCP Code Interpreter'

@description('Shared secret APIM injects as X-Backend-Auth so the container rejects calls that bypass the gateway. Leave empty to auto-generate.')
@secure()
param backendAuthToken string = ''

var effectiveBackendAuthToken = deployApim
  ? (empty(backendAuthToken) ? uniqueString(resourceGroup().id, 'mcp-backend-auth', namePrefix) : backendAuthToken)
  : ''

var tags = {
  application: 'mcp-code-interpreter'
  environment: environment
  managedBy: 'bicep'
}

var uniq = toLower(uniqueString(resourceGroup().id, namePrefix))
var registryName = take(replace('${namePrefix}acr${uniq}', '-', ''), 50)
var lawName = '${namePrefix}-law-${uniq}'
var envName = '${namePrefix}-env-${uniq}'
var identityName = '${namePrefix}-id-${uniq}'
var appName = '${namePrefix}-app-${uniq}'
var apimName = take('${namePrefix}-apim-${uniq}', 50)

// Use the registry's own login server by default so the placeholder image
// references something that exists after `azd up`. The first deployment uses
// a public mcr.microsoft.com hello-world image; CI then publishes the real
// image and the next deployment swaps it in.
var effectiveImage = empty(image)
  ? 'mcr.microsoft.com/azuredocs/containerapps-helloworld:latest'
  : image

module identity 'modules/managed-identity.bicep' = {
  name: 'identity'
  params: {
    name: identityName
    location: location
    tags: tags
  }
}

module registry 'modules/container-registry.bicep' = {
  name: 'registry'
  params: {
    name: registryName
    location: location
    tags: tags
    sku: 'Basic'
  }
}

module acrPullRole 'modules/acr-pull-role.bicep' = {
  name: 'acr-pull-role'
  params: {
    registryName: registry.outputs.name
    principalId: identity.outputs.principalId
  }
}

module workspace 'modules/log-analytics.bicep' = {
  name: 'log-analytics'
  params: {
    name: lawName
    location: location
    tags: tags
  }
}

module environmentResource 'modules/container-apps-environment.bicep' = {
  name: 'container-apps-env'
  params: {
    name: envName
    location: location
    tags: tags
    logAnalyticsCustomerId: workspace.outputs.customerId
    logAnalyticsSharedKey: workspace.outputs.primarySharedKey
  }
}

module app 'modules/container-app.bicep' = {
  name: 'container-app'
  dependsOn: [
    acrPullRole
  ]
  params: {
    name: appName
    location: location
    tags: tags
    environmentId: environmentResource.outputs.id
    userAssignedIdentityId: identity.outputs.id
    userAssignedIdentityClientId: identity.outputs.clientId
    registryLoginServer: registry.outputs.loginServer
    image: effectiveImage
    minReplicas: minReplicas
    maxReplicas: maxReplicas
    cpu: cpu
    memory: memory
    sandboxTimeoutSeconds: sandboxTimeoutSeconds
    enableKernel: enableKernel
    backendAuthToken: effectiveBackendAuthToken
  }
}

// ---- Optional APIM AI Gateway in front of the Container App ----

module apim 'modules/apim.bicep' = if (deployApim) {
  name: 'apim'
  params: {
    name: apimName
    location: location
    tags: tags
    sku: apimSku
    publisherEmail: apimPublisherEmail
    publisherName: apimPublisherName
  }
}

module mcpApi 'modules/mcp-api.bicep' = if (deployApim) {
  name: 'mcp-api'
  params: {
    apimName: apim!.outputs.name
    backendFqdn: app.outputs.fqdn
    backendAuthToken: effectiveBackendAuthToken
  }
}

output containerAppFqdn string = app.outputs.fqdn
output containerAppName string = app.outputs.name
output containerRegistryLoginServer string = registry.outputs.loginServer
output containerRegistryName string = registry.outputs.name
output managedIdentityClientId string = identity.outputs.clientId
output resourceGroupName string = resourceGroup().name
output mcpEndpoint string = 'https://${app.outputs.fqdn}/mcp'
output apimDeployed bool = deployApim
output apimGatewayUrl string = deployApim ? apim!.outputs.gatewayUrl : ''
output apimMcpEndpoint string = deployApim ? '${apim!.outputs.gatewayUrl}/${mcpApi!.outputs.apiPath}/mcp' : ''

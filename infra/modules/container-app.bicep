@description('Container App name.')
param name string

@description('Azure region.')
param location string

@description('Tags to apply to the container app.')
param tags object = {}

@description('Container Apps Environment resource ID.')
param environmentId string

@description('User-assigned managed identity resource ID.')
param userAssignedIdentityId string

@description('User-assigned managed identity client ID (for ACR pull).')
param userAssignedIdentityClientId string

@description('Container registry login server (e.g. myregistry.azurecr.io).')
param registryLoginServer string

@description('Fully-qualified container image, including registry and tag.')
param image string

@description('Container target port (must match MCP_CI_PORT).')
param targetPort int = 8000

@description('Minimum replicas. Set to 1 to keep the kernel pool warm.')
@minValue(0)
@maxValue(10)
param minReplicas int = 1

@description('Maximum replicas.')
@minValue(1)
@maxValue(30)
param maxReplicas int = 3

@description('vCPU per replica.')
param cpu string = '0.5'

@description('Memory per replica (e.g. 1Gi).')
param memory string = '1Gi'

@description('Per-call wall-clock timeout in seconds for the stateless sandbox.')
param sandboxTimeoutSeconds int = 30

@description('Whether the stateful kernel tool is enabled.')
param enableKernel bool = true

@description('Shared secret that an upstream gateway (APIM) injects as X-Backend-Auth. When non-empty, the server enforces it via ASGI middleware.')
@secure()
param backendAuthToken string = ''

var secrets = empty(backendAuthToken) ? [] : [
  {
    name: 'backend-auth-token'
    value: backendAuthToken
  }
]

var backendAuthEnv = empty(backendAuthToken) ? [] : [
  {
    name: 'MCP_CI_BACKEND_AUTH_TOKEN'
    secretRef: 'backend-auth-token'
  }
]

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: name
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${userAssignedIdentityId}': {}
    }
  }
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      secrets: secrets
      ingress: {
        external: true
        targetPort: targetPort
        transport: 'auto'
        allowInsecure: false
        traffic: [
          {
            latestRevision: true
            weight: 100
          }
        ]
        corsPolicy: {
          allowedOrigins: ['*']
          allowedMethods: ['GET', 'POST', 'DELETE']
          allowedHeaders: ['*']
          exposeHeaders: ['Mcp-Session-Id']
          maxAge: 600
          allowCredentials: false
        }
      }
      registries: [
        {
          server: registryLoginServer
          identity: userAssignedIdentityId
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'mcp-code-interpreter'
          image: image
          resources: {
            cpu: json(cpu)
            memory: memory
          }
          env: concat([
            {
              name: 'MCP_CI_HOST'
              value: '0.0.0.0'
            }
            {
              name: 'MCP_CI_PORT'
              value: string(targetPort)
            }
            {
              name: 'MCP_CI_TIMEOUT_SECONDS'
              value: string(sandboxTimeoutSeconds)
            }
            {
              name: 'MCP_CI_ENABLE_KERNEL'
              value: enableKernel ? 'true' : 'false'
            }
            {
              name: 'MCP_CI_LOG_LEVEL'
              value: 'INFO'
            }
            {
              name: 'AZURE_CLIENT_ID'
              value: userAssignedIdentityClientId
            }
          ], backendAuthEnv)
          probes: [
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: targetPort
              }
              initialDelaySeconds: 5
              periodSeconds: 30
              timeoutSeconds: 3
              failureThreshold: 3
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: targetPort
              }
              initialDelaySeconds: 3
              periodSeconds: 10
              timeoutSeconds: 3
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
        rules: [
          {
            name: 'http-concurrency'
            http: {
              metadata: {
                concurrentRequests: '20'
              }
            }
          }
        ]
      }
    }
  }
}

output fqdn string = app.properties.configuration.ingress.fqdn
output name string = app.name
output id string = app.id

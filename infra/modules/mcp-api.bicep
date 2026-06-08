@description('Name of the existing APIM service to deploy the API into.')
param apimName string

@description('Backend FQDN of the MCP server (e.g. container app default hostname).')
param backendFqdn string

@description('Shared secret injected by APIM into the X-Backend-Auth header.')
@secure()
param backendAuthToken string

@description('Per-subscription request quota over the renewal period.')
@minValue(1)
param rateLimitCalls int = 60

@description('Rate-limit renewal period in seconds.')
@minValue(15)
param rateLimitPeriodSeconds int = 60

@description('Per-subscription monthly quota.')
@minValue(1)
param quotaCalls int = 10000

@description('Quota renewal period in seconds (default 30 days).')
@minValue(3600)
param quotaPeriodSeconds int = 2592000

@description('Backend timeout in seconds. Streamable HTTP SSE streams can be long-lived.')
@minValue(60)
@maxValue(3600)
param backendTimeoutSeconds int = 600

resource apim 'Microsoft.ApiManagement/service@2023-09-01-preview' existing = {
  name: apimName
}

// ---- Named values (used by the policy via {{ ... }} substitution) ----

resource backendFqdnValue 'Microsoft.ApiManagement/service/namedValues@2023-09-01-preview' = {
  parent: apim
  name: 'mcp-backend-fqdn'
  properties: {
    displayName: 'mcp-backend-fqdn'
    value: backendFqdn
    secret: false
  }
}

resource backendTokenValue 'Microsoft.ApiManagement/service/namedValues@2023-09-01-preview' = {
  parent: apim
  name: 'mcp-backend-auth-token'
  properties: {
    displayName: 'mcp-backend-auth-token'
    value: backendAuthToken
    secret: true
  }
}

// ---- API ----

resource api 'Microsoft.ApiManagement/service/apis@2023-09-01-preview' = {
  parent: apim
  name: 'mcp-code-interpreter'
  properties: {
    displayName: 'MCP Code Interpreter'
    description: 'Sandboxed Python interpreter exposed over MCP streamable HTTP.'
    path: 'mcp'
    protocols: [
      'https'
    ]
    subscriptionRequired: true
    serviceUrl: 'https://${backendFqdn}'
    type: 'http'
    apiType: 'http'
  }
}

// MCP streamable HTTP uses POST (send), GET (open SSE stream), and DELETE (terminate session).

resource postOperation 'Microsoft.ApiManagement/service/apis/operations@2023-09-01-preview' = {
  parent: api
  name: 'post-mcp'
  properties: {
    displayName: 'POST /mcp'
    method: 'POST'
    urlTemplate: '/mcp'
    description: 'Send a JSON-RPC request or notification to the MCP server.'
  }
}

resource getOperation 'Microsoft.ApiManagement/service/apis/operations@2023-09-01-preview' = {
  parent: api
  name: 'get-mcp'
  properties: {
    displayName: 'GET /mcp'
    method: 'GET'
    urlTemplate: '/mcp'
    description: 'Open a Server-Sent Events stream for server-initiated messages.'
  }
}

resource deleteOperation 'Microsoft.ApiManagement/service/apis/operations@2023-09-01-preview' = {
  parent: api
  name: 'delete-mcp'
  properties: {
    displayName: 'DELETE /mcp'
    method: 'DELETE'
    urlTemplate: '/mcp'
    description: 'Explicitly terminate an MCP session.'
  }
}

// ---- API-level policy: AI Gateway essentials ----

var policyXml = '''
<policies>
  <inbound>
    <base />
    <set-backend-service base-url="https://{{mcp-backend-fqdn}}" />
    <set-header name="X-Backend-Auth" exists-action="override">
      <value>{{mcp-backend-auth-token}}</value>
    </set-header>
    <set-header name="X-Forwarded-Host" exists-action="override">
      <value>@(context.Request.Headers.GetValueOrDefault("Host", ""))</value>
    </set-header>
    <rate-limit-by-key
      calls="${rateLimitCalls}"
      renewal-period="${rateLimitPeriodSeconds}"
      counter-key="@(context.Subscription?.Key ?? context.Request.IpAddress)" />
    <quota-by-key
      calls="${quotaCalls}"
      renewal-period="${quotaPeriodSeconds}"
      counter-key="@(context.Subscription?.Key ?? context.Request.IpAddress)" />
  </inbound>
  <backend>
    <forward-request buffer-request="false" buffer-response="false" timeout="${backendTimeoutSeconds}" />
  </backend>
  <outbound>
    <base />
  </outbound>
  <on-error>
    <base />
  </on-error>
</policies>
'''

resource apiPolicy 'Microsoft.ApiManagement/service/apis/policies@2023-09-01-preview' = {
  parent: api
  name: 'policy'
  properties: {
    value: policyXml
    format: 'rawxml'
  }
  dependsOn: [
    backendFqdnValue
    backendTokenValue
    postOperation
    getOperation
    deleteOperation
  ]
}

// ---- Product + subscription so clients get a key ----

resource product 'Microsoft.ApiManagement/service/products@2023-09-01-preview' = {
  parent: apim
  name: 'mcp'
  properties: {
    displayName: 'MCP Code Interpreter'
    description: 'Default product gating access to the MCP Code Interpreter API.'
    subscriptionRequired: true
    approvalRequired: false
    state: 'published'
  }
}

resource productApi 'Microsoft.ApiManagement/service/products/apis@2023-09-01-preview' = {
  parent: product
  name: api.name
}

resource subscription 'Microsoft.ApiManagement/service/subscriptions@2023-09-01-preview' = {
  parent: apim
  name: 'mcp-default'
  properties: {
    displayName: 'Default MCP subscription'
    scope: product.id
    state: 'active'
    allowTracing: false
  }
}

output apiPath string = api.properties.path
#disable-next-line outputs-should-not-contain-secrets
output primarySubscriptionKey string = subscription.listSecrets().primaryKey

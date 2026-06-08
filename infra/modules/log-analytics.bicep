@description('Workspace name.')
param name string

@description('Azure region.')
param location string

@description('Tags to apply to the workspace.')
param tags object = {}

@description('Daily quota in GB. 0 = no cap.')
param dailyQuotaGb int = 0

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    workspaceCapping: dailyQuotaGb == 0 ? null : {
      dailyQuotaGb: dailyQuotaGb
    }
    features: {
      enableLogAccessUsingOnlyResourcePermissions: true
    }
  }
}

output id string = workspace.id
output customerId string = workspace.properties.customerId
#disable-next-line outputs-should-not-contain-secrets
output primarySharedKey string = workspace.listKeys().primarySharedKey

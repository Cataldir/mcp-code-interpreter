@description('Container registry name. Must be globally unique, 5-50 chars, lowercase alphanumeric.')
param name string

@description('Azure region.')
param location string

@description('Tags to apply to the registry.')
param tags object = {}

@allowed([
  'Basic'
  'Standard'
  'Premium'
])
@description('Registry SKU.')
param sku string = 'Basic'

resource registry 'Microsoft.ContainerRegistry/registries@2023-11-01-preview' = {
  name: name
  location: location
  tags: tags
  sku: {
    name: sku
  }
  properties: {
    adminUserEnabled: false
    publicNetworkAccess: 'Enabled'
    anonymousPullEnabled: false
  }
}

output id string = registry.id
output loginServer string = registry.properties.loginServer
output name string = registry.name

@description('APIM service name. Must be globally unique, 1-50 chars.')
@minLength(1)
@maxLength(50)
param name string

@description('Azure region.')
param location string

@description('Tags to apply to the APIM service.')
param tags object = {}

@allowed([
  'Consumption'
  'Developer'
  'Basic'
  'Standard'
  'Premium'
  'BasicV2'
  'StandardV2'
])
@description('APIM SKU. Consumption is serverless and cheapest; StandardV2 is the production default.')
param sku string = 'Consumption'

@description('SKU capacity (units). Ignored for Consumption.')
@minValue(0)
param skuCapacity int = 0

@description('Publisher e-mail address shown in the developer portal.')
param publisherEmail string

@description('Publisher display name shown in the developer portal.')
param publisherName string

var skuCapacityEffective = sku == 'Consumption' ? 0 : (skuCapacity == 0 ? 1 : skuCapacity)

resource service 'Microsoft.ApiManagement/service@2023-09-01-preview' = {
  name: name
  location: location
  tags: tags
  sku: {
    name: sku
    capacity: skuCapacityEffective
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    publisherEmail: publisherEmail
    publisherName: publisherName
    virtualNetworkType: 'None'
    apiVersionConstraint: {
      minApiVersion: '2021-08-01'
    }
  }
}

output id string = service.id
output name string = service.name
output gatewayUrl string = service.properties.gatewayUrl
output principalId string = service.identity.principalId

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

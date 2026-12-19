param planName string
param location string
param skuName string
param skuTier string
param tags object

// Create the F1 baseline only when absent; preserve later Azure-side tier changes.
@onlyIfNotExists()
resource appServicePlan 'Microsoft.Web/serverfarms@2024-11-01' = {
  name: planName
  location: location
  kind: 'linux'
  sku: {
    name: skuName
    tier: skuTier
    size: skuName
    family: 'F'
    capacity: 1
  }
  properties: {
    reserved: true
  }
  tags: tags
}

output id string = appServicePlan.id
output name string = appServicePlan.name


targetScope = 'resourceGroup'

@description('Azure region for the AzureOps platform resources.')
param location string = resourceGroup().location

@description('Name of the dedicated AzureOps App Service Plan.')
param appServicePlanName string

@description('Default AzureOps hosting plan SKU (F1/Free).')
param skuName string = 'F1'

@description('Azure SKU tier matching skuName.')
param skuTier string = 'Free'

param tags object = {
  application: 'AzureOps'
}

module plan './modules/app-service-plan.bicep' = {
  name: 'azureops-platform-plan'
  params: {
    planName: appServicePlanName
    location: location
    skuName: skuName
    skuTier: skuTier
    tags: tags
  }
}

output appServicePlanId string = plan.outputs.id


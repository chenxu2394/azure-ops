targetScope = 'resourceGroup'

@description('Azure region for the AzureOps web app.')
param location string = resourceGroup().location

@description('AzureOps App Service Plan created by platform.bicep.')
param appServicePlanName string

@description('AzureOps web app name.')
param appName string

param environmentName string = 'prod'

@description('Full public container image reference, including registry, package, and tag.')
param containerImage string

param alwaysOn bool = false
param authTenantId string
param authClientId string
@secure()
param authClientSecret string
param ownerObjectId string
param partners array
param allowedOrigins array = [
  'http://localhost:5173'
]
param tags object = {
  application: 'AzureOps'
  environment: environmentName
}

resource appServicePlan 'Microsoft.Web/serverfarms@2024-11-01' existing = {
  name: appServicePlanName
}

module webApp './modules/web-app.bicep' = {
  name: 'azureops-web-app'
  params: {
    appName: appName
    location: location
    planId: appServicePlan.id
    environmentName: environmentName
    containerImage: containerImage
    alwaysOn: alwaysOn
    authTenantId: authTenantId
    authClientId: authClientId
    authClientSecret: authClientSecret
    ownerObjectId: ownerObjectId
    partners: partners
    allowedOrigins: allowedOrigins
    tags: tags
  }
}

output azureOpsWebAppName string = webApp.outputs.appName
output azureOpsPrincipalId string = webApp.outputs.principalId
output azureOpsHostname string = webApp.outputs.defaultHostName


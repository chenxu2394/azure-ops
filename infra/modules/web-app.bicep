param appName string
param location string
param planId string
param environmentName string
param containerImage string
param alwaysOn bool
param authTenantId string
param authClientId string
@secure()
param authClientSecret string
param ownerObjectId string
param partners array
param allowedOrigins array
param tags object

resource app 'Microsoft.Web/sites@2024-11-01' = {
  name: appName
  location: location
  kind: 'app,linux,container'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: planId
    httpsOnly: true
    publicNetworkAccess: 'Disabled'
    siteConfig: {
      alwaysOn: alwaysOn
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      linuxFxVersion: 'DOCKER|${containerImage}'
      appSettings: [
        {
          name: 'AZUREOPS_USE_MOCK'
          value: 'false'
        }
        {
          name: 'AZUREOPS_ENVIRONMENT'
          value: environmentName
        }
        {
          name: 'AZUREOPS_SUBSCRIPTION_ID'
          value: subscription().subscriptionId
        }
        {
          name: 'AZUREOPS_MANAGEMENT_SCOPE'
          value: 'subscription'
        }
        {
          name: 'AZUREOPS_ALLOWED_ORIGINS'
          value: join(allowedOrigins, ',')
        }
        {
          name: 'AZUREOPS_AUTH_TENANT_ID'
          value: authTenantId
        }
        {
          name: 'AZUREOPS_OWNER_OBJECT_ID'
          value: ownerObjectId
        }
        {
          name: 'AZUREOPS_PARTNERS'
          value: string(partners)
        }
        {
          name: 'MICROSOFT_PROVIDER_AUTHENTICATION_SECRET'
          value: authClientSecret
        }
        {
          name: 'WEBSITES_PORT'
          value: '8000'
        }
        {
          name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE'
          value: 'false'
        }
      ]
    }
  }
  tags: tags
}

resource easyAuth 'Microsoft.Web/sites/config@2024-11-01' = {
  parent: app
  name: 'authsettingsV2'
  properties: {
    platform: {
      enabled: true
      runtimeVersion: '~1'
    }
    globalValidation: {
      requireAuthentication: true
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureActiveDirectory'
      excludedPaths: [
        '/api/v1/health'
      ]
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: authClientId
          clientSecretSettingName: 'MICROSOFT_PROVIDER_AUTHENTICATION_SECRET'
          openIdIssuer: '${environment().authentication.loginEndpoint}${authTenantId}/v2.0'
        }
      }
    }
    login: {
      tokenStore: {
        enabled: true
      }
    }
    httpSettings: {
      requireHttps: true
    }
  }
}

output appName string = app.name
output principalId string = app.identity.principalId
output defaultHostName string = app.properties.defaultHostName


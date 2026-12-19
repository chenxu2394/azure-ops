targetScope = 'subscription'

@description('Azure region for the resource group that contains the GitHub deployment identity.')
param bootstrapLocation string

@description('Resource group containing the AzureOps GitHub deployment identity.')
param bootstrapResourceGroupName string

@description('Resource group containing the AzureOps App Service plan and web app.')
param applicationResourceGroupName string

@description('Azure region for the AzureOps application resource group.')
param applicationResourceGroupLocation string

@description('Exact GitHub OIDC subject allowed to exchange a token for the deployment identity.')
param githubSubject string

@description('Name of the user-assigned identity used by AzureOps GitHub Actions.')
param identityName string = 'azureops-github'

resource bootstrapResourceGroup 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: bootstrapResourceGroupName
  location: bootstrapLocation
}

resource applicationResourceGroup 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: applicationResourceGroupName
  location: applicationResourceGroupLocation
}

module githubIdentity './identity.bicep' = {
  name: 'azureops-github-deployment-identity'
  scope: bootstrapResourceGroup
  params: {
    identityName: identityName
    githubSubject: githubSubject
  }
}

var contributorRoleDefinitionId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  'b24988ac-6180-42a0-ab88-20f7382dd24c'
)

var userAccessAdministratorRoleDefinitionId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  '18d7d88d-d35e-4fb5-a5c3-7773c20a72d9'
)

module applicationContributor './role-assignment.bicep' = {
  name: 'azureops-application-contributor'
  scope: applicationResourceGroup
  params: {
    principalId: githubIdentity.outputs.principalId
    roleDefinitionId: contributorRoleDefinitionId
    roleAssignmentName: guid(applicationResourceGroup.id, identityName, contributorRoleDefinitionId)
  }
}

module managedSubscriptionAccessAdministrator '../modules/subscription-role-assignment.bicep' = {
  name: 'azureops-managed-subscription-access-administrator'
  scope: subscription()
  params: {
    principalId: githubIdentity.outputs.principalId
    roleDefinitionIds: [
      userAccessAdministratorRoleDefinitionId
    ]
  }
}

output clientId string = githubIdentity.outputs.clientId
output principalId string = githubIdentity.outputs.principalId
output tenantId string = tenant().tenantId
output subscriptionId string = subscription().subscriptionId
output bootstrapResourceGroupName string = bootstrapResourceGroup.name
output applicationResourceGroupName string = applicationResourceGroup.name

@description('Optional: Location for all resources. Default is the resource group location')
param location string = resourceGroup().location

@description('Required: The AI Foundry base name (max 12 characters)')
param aiFoundryBaseName string

@description('Managed Identity that will be given access to the AI Foundry Resource')
param roleAssignedManagedIdentityPrincipalIds string[] = []

@description('Tags for resources')
param tags object = {}

@description('Optional: Model deployments created in the AI Foundry account. Each item has name, model { format, name, version } and sku { name, capacity }. The default is gpt-4.1-mini and gpt-4.1 (GlobalStandard, capacity 100). Override it with a region and quota that fit your subscription (see infra/README.md).')
param aiModelDeployments array = [
  {
    model: {
      format: 'OpenAI'
      name: 'gpt-4.1-mini'
      version: '2025-04-14'
    }
    name: 'gpt-4.1-mini'
    sku: {
      capacity: 100
      name: 'GlobalStandard'
    }
  }
  {
    model: {
      format: 'OpenAI'
      name: 'gpt-4.1'
      version: '2025-04-14'
    }
    name: 'gpt-4.1'
    sku: {
      capacity: 100
      name: 'GlobalStandard'
    }
  }
]

// Ensure unique role assignments
var uniqueRoleAssignmentManagedIdentities = union(roleAssignedManagedIdentityPrincipalIds, roleAssignedManagedIdentityPrincipalIds)

module aiFoundry 'br/public:avm/ptn/ai-ml/ai-foundry:0.5.0' = {
  params: {
    // Required parameters
    baseName: aiFoundryBaseName
    location: location
    tags: tags
    // Non-required parameters
    aiFoundryConfiguration: {
      // accountName: '<accountName>'
      allowProjectManagement: true
      createCapabilityHosts: false
      disableLocalAuth: true
      location: location
      project: {
        desc: 'AI Foundry project for ContentFlow Solution Accelerator'
        displayName: 'ContentFlow'
        name: 'contentflow-project'
      }
      roleAssignments: [
          for principalId in uniqueRoleAssignmentManagedIdentities: {
            principalId: principalId
            principalType: 'ServicePrincipal'
            roleDefinitionIdOrName: '53ca6127-db72-4b80-b1b0-d745d6d5456d' // 'Azure AI User'
          }
        ]
      sku: 'S0'
    }
    aiModelDeployments: aiModelDeployments
    // aiSearchConfiguration: {
    //   name: '<name>'
    //   privateDnsZoneResourceId: '<privateDnsZoneResourceId>'
    //   roleAssignments: [
    //     {
    //       principalId: '<principalId>'
    //       principalType: 'ServicePrincipal'
    //       roleDefinitionIdOrName: 'Search Index Data Contributor'
    //     }
    //   ]
    // }
    // // baseUniqueName: '<baseUniqueName>'
    // cosmosDbConfiguration: {
    //   name: '<name>'
    //   privateDnsZoneResourceId: '<privateDnsZoneResourceId>'
    //   roleAssignments: [
    //     {
    //       principalId: '<principalId>'
    //       principalType: 'ServicePrincipal'
    //       roleDefinitionIdOrName: 'Cosmos DB Account Reader Role'
    //     }
    //   ]
    // }
    includeAssociatedResources: false
    // keyVaultConfiguration: {
    //   name: '<name>'
    //   privateDnsZoneResourceId: '<privateDnsZoneResourceId>'
    //   roleAssignments: [
    //     {
    //       principalId: '<principalId>'
    //       principalType: 'ServicePrincipal'
    //       roleDefinitionIdOrName: 'Key Vault Secrets User'
    //     }
    //   ]
    // }
  }
}


output aiProjectName string = aiFoundry.outputs.aiProjectName
output aiServicesName string = aiFoundry.outputs.aiServicesName
output location string = location

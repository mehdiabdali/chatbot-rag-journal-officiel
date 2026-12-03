# Service 1

## Rôle du service

Le Service 1 est le premier microservice chargé de la consolidation des documents du Journal Officiel du Sénégal.

Son rôle est de lire les données déjà présentes dans la base SQL PostgreSQL, puis de transformer chaque ligne SQL en document normalisé.

Ce service ne fait pas encore :
- de segmentation ;
- de vectorisation ;
- d’indexation dans Qdrant ;
- de génération de réponse.

Il prépare simplement les documents pour les services suivants.


## Place dans le pipeline RAG

Le projet est organisé en plusieurs microservices :

1. Service 1 : consolidation / ingestion depuis PostgreSQL
2. Service 2 : segmentation
3. Service 3 : vectorisation
4. Service 4 : indexation Qdrant
5. Service 5 : recherche / retrieval
6. Service 6 : génération de réponse LLM


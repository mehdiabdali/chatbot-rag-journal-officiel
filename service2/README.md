# Service 2 - Segmentation

## Rôle du service

Le Service 2 est le microservice chargé de la segmentation des documents du Journal Officiel du Sénégal.

Il reçoit un document consolidé provenant du Service 1, récupère son texte et ses métadonnées, puis découpe ce document en segments appelés aussi chunks.

Ces segments seront ensuite envoyés au Service 3 pour être transformés en embeddings.



## Place dans le pipeline RAG

Le projet est organisé en plusieurs microservices :

1. Service 1 : consolidation / ingestion depuis PostgreSQL
2. Service 2 : segmentation
3. Service 3 : vectorisation
4. Service 4 : indexation Qdrant
5. Service 5 : recherche / retrieval
6. Service 6 : génération de réponse LLM


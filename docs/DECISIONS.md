# Decision log and AI disclosure

- Team B uses Pinecone Starter. Earlier AI advice favoured Qdrant before the brief was available. The assignment explicitly assigns Pinecone and permits Qdrant only as a fallback. We kept Pinecone.
- The owner needs evidence about data and access. Internal graph traversal, automatic attack prevention and a trained graph model would require different evidence. We kept six explainable checks. Earlier advice also conflated response size with read-unit cost. The catalog uses the documented fetch model.
- Only the assessment was supplied. The live Pinecone test used fictional data and an isolated namespace per collection. Pinecone rejected a planted zero vector during upsert. We moved that check to local preflight and verified 98 documents by ID in three fetches (10 reported RU). Two zero vectors stayed local. No evaluator data was tested.
- The log represents completed events. Trust delegated IDs only from a verified server log. Otherwise attribute activity to the observed principal, never infer an employee from IP or text. Peer groups use attribution type because no role directory is available. Baselines use active dates and a fixed timezone offset.
- AI assistance included literature and vendor documentation review, implementation, fixtures, automated tests and drafting. The initial mocked freshness test skipped the first missing response. It was corrected and rerun. Synthetic success is not a measured production detection rate.
- Human contribution and time record remains unreported. Record actual work before submission. Do not assign AI-generated work to either person.

| Team member | Actual tasks and review | Actual time |
|---|---|---|
| Pulkit | Pending team entry | Pending |
| Faizan | Pending team entry | Pending |

Both people should be ready to explain the denominators, score arithmetic, limitations and one code change.

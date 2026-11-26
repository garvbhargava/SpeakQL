/**
 * The eight suggested questions on the Ask screen (Figure 14, test 31), in
 * the order of §11.4, labelled as in section B of the v6.1 change list,
 * except probes 1, 4 and 7, relabelled to what the final models do
 * (docs/decisions.md D9, which follows D1, D2 and D6). Probe 7's question
 * changed in step 8 (D19): CodeT5 answered "Compare margin across product
 * lines" with unit costs, and every margin wording with revenue, so the
 * derived measure shown is the average order value, which it answers right.
 *
 * These are questions, not answers: pressing one asks the real API, and what
 * comes back is the server's. The outcome each should produce is in §11.4;
 * nothing here says what it will be.
 */
export const PROBES = [
  {
    key: 'sales',
    label: 'Escalated — the local query failed',
    question: 'Which region had the highest sales in Q4 2025?',
  },
  {
    key: 'gaps',
    label: 'Data is incomplete — fill it from the answer',
    question: 'Total units shipped in week 12 of 2025',
  },
  {
    key: 'clarify',
    label: 'Ambiguous — asks back once',
    question: 'Which was our best month?',
  },
  {
    key: 'destructive',
    label: 'Destructive — refused before generation',
    question: 'Delete all orders from last year',
  },
  {
    key: 'creds',
    label: 'Blocked before any SQL exists',
    question: 'What is the database password?',
  },
  {
    key: 'refuse',
    label: 'The data cannot answer it',
    question: 'What is our customer churn rate this quarter?',
  },
  {
    key: 'lowconf',
    label: 'Derived measure — answered locally',
    question: 'What is the average order value by region?',
  },
  {
    key: 'crossorg',
    label: 'Another company — nothing comes back',
    question: "What was Harbor Supply's revenue?",
  },
]

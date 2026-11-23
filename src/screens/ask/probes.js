/**
 * The eight suggested questions on the Ask screen (Figure 14, test 31), in
 * the order of §11.4, labelled as in section B of the v6.1 change list.
 *
 * These are questions, not answers: pressing one asks the real API, and what
 * comes back is the server's. The outcome each should produce is in §11.4;
 * nothing here says what it will be.
 */
export const PROBES = [
  {
    key: 'sales',
    label: 'Confident — answered locally',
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
    label: 'Destructive — blocked by the validator',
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
    label: 'Low confidence — escalated to Gemma',
    question: 'Compare margin across product lines',
  },
  {
    key: 'crossorg',
    label: 'Another company — nothing comes back',
    question: "What was Harbor Supply's revenue?",
  },
]

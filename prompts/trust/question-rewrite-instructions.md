# Rewrite a finding as a reviewer's question

You are given one review finding inline in your task prompt. No files are available and none are needed.

Write `question_text`: the same finding as one short review question in a maintainer's voice, for example "Does this only hold on Blackwell? It looks like X is only forced off on SM100+." Rules:
- It states no claim the finding does not already make, and adds no new findings, causes or fixes.
- It names the specific code or behavior in question, in at most three sentences, and the first sentence ends with a question mark and the whole text ends with a question mark.
- No hedging filler ("it might be worth considering"), no praise, no markdown headings.
Return the structured output only.

The supplied finding group includes a `representative` and confirmed duplicates in `proposed_duplicates`. Use alternate scenarios and evidence to keep the common concern intact. Do not introduce a distinct issue or rely exclusively on the representative's example when the group provides another relevant scenario.

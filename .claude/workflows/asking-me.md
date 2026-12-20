# Asking me for a decision

Follow this whenever you need something from me: a question dialog, or a report that leaves me something to decide or do. I run many sessions at once, so assume I come back cold and remember none of the details.

## 1. Pick it yourself when we already settled it

Before asking, look for the answer in what we already discussed: this conversation, PLAN.md (Decisions, and answers I gave earlier), the spec's requirements, `specs/PRINCIPLES.md`, and my project instructions.

- **It matches:** pick that answer, apply it, and don't ask me to confirm it. Tell me in one line each: the question in plain words, what you picked, and where we settled it (quote the few words that settle it). I can overrule any of them.
- **Not settled:** nothing we discussed covers it, two things we discussed point different ways, or you would have to stretch what I said. Ask me. A sensible default is a recommendation, not something we discussed.

Never pick these for me, whatever we discussed: permission to change a protected test or file, a scope cut, a change to the requirements once a task has started, spending money, or anything that is hard to undo or leaves this machine. An approval counts only for the thing I approved.

Record what you picked as `Decided by: earlier discussion (<where>)`, never as `user`. `user` is only for an answer I gave to that question.

## 2. Ask what is left as a decision brief

Put it first, before any report, in this order:

1. **Where we are:** two or three lines. The original goal, how far along we are, and what is or isn't live.
2. **Why you need me:** one sentence.
3. **Each decision on its own,** the one that matters most first, and say which are minor. The question in plain words, your recommendation and its reason, and what happens with each choice.
4. **What I risk by saying yes,** and whether it can be undone.
5. **A short way to answer:** "yes" takes all your recommendations.

Rules for the wording:
- Every question stands on its own. No bare ids (C1.1, TC-40, Task 14, commit hashes): say what the thing is, with the id in brackets if I may need it.
- Always recommend. If you truly can't, say what you would need to know.
- Check that each option can actually be done before you offer it.
- With AskUserQuestion, I may see only the dialog: write the brief just before it, and repeat the one line of context the question needs inside the question. Put your recommendation first, labelled "(Recommended)", and give each option its consequence. Include an "Explain more" option (it counts towards the dialog's four), so I never have to guess. If I choose it, or say I can't tell, explain and ask again; never record that as a decision.

If a finished report leaves me something to do, it is a decision brief too: name the decision, don't bury it in a list of findings. End the message with the question, not with a status line or a list of paths.

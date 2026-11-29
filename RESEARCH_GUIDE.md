# KAPPY prospecting playbook

This is the research side of KAPPY's venue discovery and loyalty app, not the merchant PWA or a tool for automated outreach.

## Submit and review

1. Paste one venue name or one full Maps link per line. A city or neighborhood narrows the search. For a branch-sensitive inquiry, add a branch street or address. Use the branch candidates if the input is ambiguous. A Maps link is an identity hint, not permission to export Google content. If only a short Maps link is available, open it in your own browser and use the full branch link or venue name shown there.
2. Check the name and address first. Then check each claim's linked source, date, and scope. Open public evidence in your normal browser; do not submit venue forms on someone else's behalf from this tool.
3. Treat official contact channels as prospective lead routes only. People are shown only when public evidence explicitly names them in a relevant professional capacity. Never transfer private details or guess an email.
4. Public gallery links are for review. A visual preview is not a license. Use venue-approved assets for any app publication and record attribution and rights. Do not copy Google Maps photos, reviews, or restricted bulk data into a catalogue.
5. Before updating the Google Sheet manually, match on its existing Record key plus exact branch address. The prototype's ID is a research identifier and may not match an existing sheet key. Keep the quick and comprehensive tabs aligned on the sheet's existing ID. Do not overwrite owner-confirmed data using a weaker result. A review export is not an import or a publication action.

## Editable model guidance

Edit `prompts/research.md` to adjust the research rules used by the local model. Use the supplied examples instead of asking the model for confidence percentages. The model must cite supplied evidence, and server-side validation is separate. Do not add credentials, private contacts or internal production data to the prompt. This version is research-only; no Sheet write, app write, email or marketing step is connected.

## Evidence labels

- Official means a relevant primary source for the exact claim and branch.
- Reported means a third party claims it; review before app use.
- Conflicting means credible sources disagree about the same field and scope.
- Not verified means insufficient evidence; it never means no.
- Demo examples are dated snapshots to test the workflow, not current promises.

## Suggested team acceptance check

Try an exact branch and a name with two branches; a full and a short Maps link; one batch with an unknown; a pet rule with only a dated event; a pickup/regular-hours mismatch; and a contact/offer with insufficient evidence. Check that source URLs actually support what you see. Use a local model with mixed Khmer and English before inviting more teammates.

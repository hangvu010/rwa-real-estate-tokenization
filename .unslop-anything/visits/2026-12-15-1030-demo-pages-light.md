# Visit: demo pages, light treat

Command: treat (light). Preset: none applied; kept the existing "Sổ cái" design system (paper background, jade accent). Closest named preset is monochrome, but applying it would replace the brand accent.

Changes: bare `ds-btn` (no variant, transparent) made primary on governance list CTA, motion wizard Next/Submit, motion detail actions, disclosures save draft; wizard eyebrow no longer tracked caps; login lab-accounts header stacked so title and note don't break mid-word; KYC title "Onboarding KYC" -> "Đăng ký KYC"; KYC claim status raw "approved" -> Vietnamese label.

Left alone: detector placeholder-label hits (inside Field labels), status dots that are real status badges, template names containing "buyback", raw audit action names.

Verification: tsc, eslint, build clean; make e2e 22 passed.

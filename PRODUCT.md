# Product: social-drafts dashboard

## Surface & Mode
- Platform: web page (local or tailnet), standalone or framed in the hub (`in-hub`, hub-owned theme); desktop 1440, mobile 390 / touch 448.
- Mode: Operate (follow the week's posts from draft to approved, scheduled and published; see what waits for a gesture).

## Users & Job
- Primary user: a solo creator running several brand accounts (Piktechs, KSUR) through a review queue and Buffer/Browsie.
- Core job: know what needs approval or a click, what is scheduled, what went out, and open the review queue or account.
- Day-1 experience: calm empty lists ("Nothing scheduled.", "Nothing needs you."); a refresh or load error says what happened with Retry.

## Mental Model (<= 4 objects)
1. Home: Needs you alerts, next posts, tiles (Scheduled, Published 7 d, Buffer slots), Projects and Accounts folds.
2. Posts: every post filtered by project, account and state (Upcoming, Needs you, Published, Paused, All), grouped by week.
3. Accounts: Buffer channels and X accounts with automation state, slots and counts; one account page with its facts and posts.
4. Projects: brand groups of accounts, with their counts and next post.

## Real Volume & Constraints (measured 2026-12-29)
- Instance has 2 projects (Piktechs, KSUR), several accounts and weekly posts; demo mock used 6 posts across 5 states and 4 accounts.
- Preserved: routes (`#/`, `#/projects`, `#/project/<id>`, `#/accounts`, `#/account/<id>`, `#/posts?status=&project=&account=`), Refresh, Review link, Retry, folds, table row keyboard Enter, hub handshake, `/api/social`, `/api/status`, media/avatar endpoints.
- Folded: Projects and Accounts tables can collapse on Home; long post text stays behind "Full text"; table columns hide on small screens.

## Surfaces
- Light and dark neutral themes; 44 px touch targets, 16 px inputs, bottom tab bar on phones; keyboard pickers, focus visible, reduced motion.

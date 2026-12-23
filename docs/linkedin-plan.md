# Plan: publish to a real LinkedIn Page

Goal: an approved LinkedIn post goes to CodeDock's Page at the chosen time, and its real results feed the
Analytics Agent. Other platforms stay simulated. Status: **built and tested against a fake LinkedIn
server. Not yet tried with the real one.** Image and text posts work; video does not.

Facts marked * come from search extracts of LinkedIn's documentation (December 2026), not from reading the full
pages. Confirm them in the developer portal before building on them.

## What LinkedIn requires

- Posting as a Page uses the **Community Management API**, which is only for **registered legal organisations**
  with a commercial use case.*
- It must be the **only product on the developer app**, so use a new app for it.*
- **Development tier** review asks for a verified business email, legal name, registered address, website,
  privacy policy, and an app verified by a super admin of the Page.*
- A **rejected app cannot apply again**; you need a new app. Get the details right the first time.*
- Development tier has call limits. Moving to **Standard tier** is due within 12 months and needs a screen
  recording of the working app, including the sign-in consent.*
- The person who connects the Page must be its administrator (posting and statistics together need this).*

## Two problems to fix before anything can go live

1. **Old approvals must not become real posts.** Today a post approved and scheduled while LinkedIn is simulated
   would go out for real once a Page is connected. Connecting, changing or disconnecting an account will cancel
   LinkedIn schedules and withdraw approvals. The destination account also becomes part of what is approved.
2. **Old simulated posts must stay simulated.** Metrics currently use the brand's *current* connection. Each
   publication will remember which adapter and account it used.

## Build steps

1. **Safety changes above**: migration `0003`, `publishing/service.py`, the approval trigger, tests.
2. **Token storage**: access and refresh tokens encrypted with a separate `TOKEN_ENCRYPTION_KEY`, never sent to
   the browser, logs or AI.
3. **Connect LinkedIn** on the Brand page, owners only: LinkedIn consent, then choose a Page from those the person
   administers. Show the Page, who connected it and when it expires. Add Disconnect.
4. **Token expiry**: access tokens last 60 days. Refresh tokens last a year but may not be enabled for our app.*
   Warn 14 days ahead and hold posts for a person if the token has expired.
5. **`platforms/linkedin.py`, text posts first**: `POST /rest/posts` with the `Linkedin-Version` header.* Escape
   reserved characters such as `( ) _ * #`,* because unescaped text may be cut off silently.
   - Clear refusal, such as no permission: marked failed, a person can retry.
   - Timeout or server error: "Check platform". Never retried automatically.
6. **Images**: upload through the Images API before creating the post. Video comes later.
7. **Results**: `organizationalEntityShareStatistics`, which covers the last 12 months.* Sources disagree on whether
   it accepts every kind of post ID, so test this with the first real post. Delete stored results after one year.*
8. **Labels**: the publish button names the real Page, for example "Publish to CodeDock on LinkedIn".

## How we test it

- Automated tests against a fake LinkedIn server: success, refusal, timeout, expired token, awkward characters,
  no double posting, and no secrets in logs.
- One real text post, approved and published by you, then an image post, then checking its statistics.
- LinkedIn offers no undo we should rely on, so use a test Page if you can.

## Also needed

- A public HTTPS address for the app, for the team to use it and for scheduled posts to go out reliably. While it
  runs on a laptop, posts only go out when the laptop is on.
- Google sign-in instead of development sign-in. **Required before connecting a real account**: development
  sign-in lets anyone who can open the app sign in as anyone, including an approver.

## Open questions

- Do LinkedIn's data terms allow sending Page statistics to Gemini for insights? Until confirmed, write insights for
  real LinkedIn results with plain rules, not AI.
- Will LinkedIn enable refresh tokens for this app? If not, someone reconnects about every 60 days.
- Which redirect addresses does the developer portal accept for local testing?

## Sources

- [Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api)
- [Community Management app review](https://learn.microsoft.com/en-us/linkedin/marketing/community-management-app-review)
- [Community Management migration guide](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/community-management-api-migration-guide)
- [Increasing access](https://learn.microsoft.com/en-us/linkedin/marketing/increasing-access)
- [API partner support guide](https://learn.microsoft.com/en-us/linkedin/shared/linkedin-api-partner-support-guide)
- [Share statistics](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/organizations/share-statistics)
- [Refresh tokens](https://learn.microsoft.com/en-us/linkedin/shared/authentication/programmatic-refresh-tokens)
- [Text format](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/little-text-format)
- [Versioning](https://learn.microsoft.com/en-us/linkedin/marketing/versioning)
- [Data storage requirements](https://learn.microsoft.com/en-us/linkedin/marketing/data-storage-requirements)
- [Restricted uses](https://learn.microsoft.com/en-us/linkedin/marketing/restricted-use-cases)

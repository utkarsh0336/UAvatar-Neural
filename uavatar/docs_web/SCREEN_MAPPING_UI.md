# UAvatar — Screen Mapping (UI references → routes/components)

Status: UAV-001, 2026-11-24. Every original image under `docs_web/` was opened (24 files). Originals are untouched;
QA captures go to `web/frontend/qa/captures/` (never into `docs_web/`). Filenames are exact. Several screenshot
names contain a narrow no-break space (U+202F) before `AM`/`PM`; tools must glob them (`Screenshot*3.10.34*`).

**Filenames do not always describe content.** Mapping is by what each image actually shows.

## 1. Reference inventory

| # | Exact filename | Size (px) | Actually shows | Route / component | State | PRD | Use |
|---|---|---|---|---|---|---|---|
| 1 | `image(4) (1).png` | 1774×1256 | Login: left brand panel + right "Welcome back" card, Google/Microsoft, email/password, keep-signed-in | `/login` · `AuthLayout`, `LoginForm`, `OAuthButtons` | default (filled sample) | UI-01 | Visual reference |
| 2 | `Page-2(1) (1).png` | 884×544 | "Choose Your AI Video Avatar": 3 preset cards + "Create Your Custom Avatar" | `/video` · `AvatarPicker` | Nancy card active; other cards Coming Soon | UI-02, UI-11 | Visual reference |
| 3 | `Screenshot 2026-08-08 at 9.35.09 AM(1) (1).png` | 1758×1090 | Live video: nav expanded, history panel, video, captions bar, control dock, camera tile, live transcript | `/video/session/:id` · `VideoSession`, `HistoryPanel`, `TranscriptPanel`, `ControlDock`, `CaptionBar` | history shown, transcript shown | UI-02/04/05/06/07 | **Primary** live-video reference |
| 4 | `image(5) (1).png` | 884×545 | Same layout, small capture | `/video/session/:id` | history + transcript shown | UI-02/04/05/06 | Secondary |
| 5 | `image(20261120-053302) (1).png` | 888×562 | Live video: history shown, **transcript/camera panel hidden** ("Show Panel") | `/video/session/:id` | transcript hidden | UI-02/04/07 | Visual reference. Brief said this clipboard capture duplicates video selection: **it does not**; it is the panel-hidden live state |
| 6 | `Screenshot 2026-08-08 at 1.57.45 PM(1) (1).png` | 741×462 | Live video: nav **collapsed** (icon rail), no history, transcript + camera shown | `/video/session/:id` | nav collapsed, history collapsed | UI-02/04 | Visual reference |
| 7 | `image(9) (1).png` | 744×464 | Live video: nav collapsed, history + transcript hidden (video-dominant) | `/video/session/:id` | all side panels hidden | UI-02/07 | Visual reference (fullscreen is browser Fullscreen API, separate) |
| 8 | `Screenshot 2026-08-08 at 3.11.11 PM(1) (1).png` | 1562×970 | "Start a Voice Session": expert picker + language (English/Hindi) + start button | `/voice` · `VoiceSetup` | Nancy selectable; others Coming Soon | UI-03, UI-11 | Visual reference |
| 9 | `image(8) (1).png` | 1514×948 | Voice session: history panel, avatar disc, "Tap to speak", mic button, dock (Mute/Pause/English/Hide/End), live transcript | `/voice/session/:id` · `VoiceSession` | transcript shown | UI-03/04/05/06 | **Primary** voice reference |
| 10 | `Animated(1) (1).jpg` | 1522×942 | Voice session with **transcript hidden** (dock shows "Transcript") | `/voice/session/:id` | transcript hidden | UI-03/04/05 | Visual reference. Filename says "Animated": content is the voice session |
| 11 | `Page-1(1) (1).png` | 1754×1094 | Builder step 1 "Choose Avatar Style" (Realistic / Animated / 3D Stylized) + live preview chips | `/builder/1` · `BuilderLayout`, `StyleStep` | Coming Soon | UI-08, UI-10 | Visual reference |
| 12 | `room_haze_off_on (1).jpg` | 1770×1146 | Builder step 2 "Choose Gender" | `/builder/2` · `GenderStep` | Coming Soon | UI-08, UI-09 | Visual reference. Filename says room haze: content is builder step 2 |
| 13 | `image(6) (1).png` | 1786×1142 | Builder step 3 "Customize Appearance" (skin, hair style, hair colour) | `/builder/3` · `AppearanceStep` | Coming Soon | UI-08, UI-09 | Visual reference |
| 14 | `image(7) (1).png` | 1770×1100 | Builder step 4 "Choose Outfit" | `/builder/4` · `OutfitStep` | Coming Soon | UI-08, UI-12 | Visual reference |
| 15 | `Screenshot 2026-08-08 at 3.09.52 PM(1) (1).png` | 1748×1076 | Builder step 5 "Name & Expertise" | `/builder/5` · `NameStep` | Coming Soon | UI-08 | Visual reference |
| 16 | `Screenshot 2026-08-08 at 3.11.00 PM(1) (1).png` | 1786×1114 | Builder step 6 "Voice & Final Review" + summary + "Create Avatar & Start Session" | `/builder/6` · `ReviewStep` | Coming Soon (final button disabled) | UI-08 | Visual reference |
| 17 | `image(10) (1).png` | 1065×649 | Notifications (light content area), tabs, cards | `/notifications` · `NotificationsPage` | nav expanded | — (beyond V1 PRD) | Visual reference; see §3 |
| 18 | `3D-Stylized(1) (1).jpeg` | 866×533 | Notifications with nav **collapsed** | `/notifications` | nav collapsed | — | Visual reference. Filename says 3D Stylized: content is Notifications |
| 19 | `Screenshot 2026-08-08 at 3.10.20 PM(1) (1).png` | 617×783 | Help Center: hero search, categories, FAQ accordion, articles, contact cards | `/help` · `HelpCenterPage` | FAQ item expanded | — | Visual reference; see §3 |
| 20 | `LP-img(1) (1).jpeg` | 618×597 | Profile: banner, stats, personal info, default avatar, notification prefs, security | `/profile` · `ProfilePage` | default | UI-01 (profile/prefs API) | Visual reference; see §3 |
| 21 | `Screenshot 2026-08-08 at 3.10.34 PM(1) (1).png` | 1920×1080 | Real Nancy render, 2×2 (full body / close-up, two lighting variants) | Avatar poster / `NancyPoster` asset source | — | UI-02 | **Authorized Nancy imagery** (project's own render) |
| 22 | `image(3) (1).png` | 816×1024 | Stock-style male portrait | none | — | — | Reference content only; **not used** (no authorization record) |
| 23 | `Page-3(1) (1).png` | 640×480 | Spotify logo (third-party trademark) | none | — | — | **Must not be used** (unrelated brand art) |
| 24 | `Screenshot 2026-08-08 at 3.11.22 PM(1) (1).png` | 500×500 | Deadpool figure (third-party character) | none | — | — | **Must not be used** (unrelated character art) |

**Missing:** `SP-img(1).jpeg` is not present in `docs_web/` (checked 2026-11-24). Not blocking: no screen depends on it.
**No reference exists for:** Dashboard, Saved Conversations list page, Register, Forgot/Reset password, Verify email,
error/permission states, mobile layouts. These will be derived from the same design system and flagged in
`UI_VISUAL_QA.md` as "no reference — design-system derived".

## 2. Reference content vs. product content

Sample people (Priya, Marcus, Ananya, Shreya, David, "Rahul Sharma"), "SPM MEDICARE AI" window title, "Mariox"
branding, stats (500K+, 98%, 12 day streak), sample transcripts, credentials (`password123`) and HR-policy text are
**reference content**. The product shows: UAvatar branding, the signed-in user's real name/initial, the real
Nancy (item 21 poster + live stream), real transcripts, and no invented stats. The cartoon "Ananya" and stock
portraits are replaced by Nancy (live) or neutral Coming-Soon placeholders.

## 3. Screens beyond the approved V1 scope (flagged, not built as functional)

| Screen | V1 treatment (proposed) | Needs owner decision? |
|---|---|---|
| Dashboard | Landing after login: Start video / Start voice / recent saved conversations — all real data. No stats | No (uses V1 features only) |
| Notifications | Page renders with an empty state ("No notifications yet"); tabs present; no backend (no table in DB design) | **Yes** — a notifications feature needs a 12th table/API not in the approved design |
| Help Center | Static, locally authored help content about V1 features; search filters local FAQ; Live Chat/Ticket/Call cards shown as Coming Soon | No |
| Profile | Real `GET/PATCH /users/me` (display name) + preferences (language, captions, reduced motion); Sign out; Change password via reset flow; "Active sessions" + 2FA shown Coming Soon; department/manager/stats omitted (not in DB) | 2FA / session list = **yes** if wanted in V1 |
| Top bar "Ask AI", search, streak | Search limited to saved-conversation titles; streak omitted | No |
| Pinned conversations (history panel) | Shown as "Recent" only — no `pinned` column in DB design | **Yes** if pinning wanted |

## 4. Acceptance criteria per V1 screen (summary — full list in TEST_MATRIX_UI.md)

- **/login, /register, /forgot, /reset, /verify** (UI-01): real API; field errors; generic messages (no account
  enumeration); OAuth buttons start real OIDC; keyboard order matches visual order; visible focus.
- **/video** (UI-02): Nancy card starts `POST /sessions {mode:"video"}`; capacity-full → voice-only offer dialog.
- **/video/session/:id** (UI-02/04/05/07): private stream plays; captions bar + transcript update from WS events;
  Mute/Camera/Language/Hide Panel/Fullscreen/End wired; history panel lists real saved conversations; Save button.
- **/voice, /voice/session/:id** (UI-03/04/05): mic permission states; tap-to-speak + interrupt; Pause = stop
  listening; transcript show/hide; End releases session.
- **/conversations** (UI-06): list, open, rename (If-Match), delete (confirm), resume.
- **/builder/1..6** (UI-08..12): visual flow navigable; all choices except Nancy defaults visibly disabled with
  "Coming Soon"; final "Create Avatar & Start Session" disabled.

# UAvatar V1 — Visual QA

Method: Playwright captures each mapped screen at the reference's own viewport (SCREEN_MAPPING_UI.md §1 sizes,
minus the "SPM MEDICARE AI" window-title strip), saved to `web/frontend/qa/captures/` — never into docs_web/.
Dynamic regions (video, transcript text, names, timestamps) are masked for strict comparison. Responsive layouts
(390, 768, 1280, 1920 wide) are checked separately. Screens without a reference are marked "design-system derived".

| Screen | Reference | Capture | Diff / notes | Result |
|---|---|---|---|---|
| Login | image(4) (1).png @1724x1120 | qa/captures/login.png | Layout, card, OAuth buttons, form, CTA match; UAvatar branding + Nancy replace Mariox sample; no fake stats | Pass (visual, unmasked) |
| Builder step 1 | Page-1(1) (1).png @1724x1042 | qa/captures/builder1.png | Header, stepper, preview + chips, cards with thumbnails (Nancy / neutral placeholders), Back/Continue | Pass (Coming Soon) |
| Live video | Screenshot 9.35.09 AM @1758x1040 | qa/captures/video_session2.png | Real Nancy stream, LIVE badge, title, dock, transcript panel, history panel; no hint text | Pass (functional + visual) |
| Video picker / Voice setup | Page-2 / Screenshot 3.11.11 | qa/captures/video.png, voice.png | Captured; other avatars shown as Coming Soon placeholders (sample people removed) | Not reviewed |
| Video picker | Page-2(1) (1).png @1768x1088 | qa/captures/video_picker.png | Layout match; Nancy card = OpenTalking Nurse Nancy (nancy-portrait.jpg regenerated from New-Nancy.jpg); side cards stay Coming Soon (no rights to sample people) | Pass (2026-11-28) |
| Voice setup | Screenshot 3.11.11 PM @1562x970 | qa/captures/voice_setup.png | Fixed: 5 expert cards (was 4, badge wrapped); Start directly under language; "Custom topic & avatar setup" link; device selectors kept but collapsed ("Voice & audio devices", auto-open when mic blocked/missing) | Pass (2026-11-28) |
| Voice session | image(8) (1).png @1514x948 | qa/captures/voice_session.png | Layout match; fixed stretched "You" badge; voice picker kept above dock (functional) | Pass (2026-11-28) |
| Voice session, transcript hidden | Animated(1) (1).jpg | qa/captures/voice_session_hidden.png | Match ("Transcript" dock button) | Pass (2026-11-28) |
| Notifications | image(10) (1).png @1065x649 | qa/captures/notifications.png | Fixed top bar: "Ask AI" wrapped to 2 lines; avatar chevron added. Empty state kept (no notifications feature in V1; no sample data) | Pass (2026-11-28) |
| Help Center | Screenshot 3.10.20 PM | qa/captures/help.png | Match; "Still need help?" now 4 in a row from 1024 px; invented stats omitted | Pass (2026-11-28) |
| Profile | LP-img(1) (1).jpeg | qa/captures/profile.png | Pill toggle switches (role=switch); AI Conversations = real saved count; other stats "—" (no V1 data) | Pass (2026-11-28) |

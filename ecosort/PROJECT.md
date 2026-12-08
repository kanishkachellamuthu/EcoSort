# EcoSort  Smart Waste Segregation Web App
### Campus Pilot  Kongu Engineering College

---

## Problem
- Waste is dumped mixed; people do not know which bin to use.
- Workers handle mixed waste by hand (health hazard).
- No data on problem areas / overflow points.

## Solution
A web app where:
1. **AI identifies** a waste item from a photo and shows the correct bin.
2. A **chatbox** answers waste-related questions.
3. A **worker screen** gives simple audio-visual guidance.
4. An **admin dashboard** shows reports and analytics.

---

## The 4 Bins
| Bin       | Colour  | Hex       |
|-----------|---------|-----------|
| Wet       | Green   | #4CAF50   |
| Dry       | Blue    | #2196F3   |
| Hazardous | Red     | #F44336   |
| E-waste   | Purple  | #9C27B0   |

---

## User Roles
1. **Citizen**  logs in with a Household ID + OTP (demo only, no real SMS).
2. **Waste Worker**  logs in with a PIN (fingerprint / face via passkeys later).
   - Needs: big Photo button, big Speak button, language switch (Tamil / Hindi / English), full-screen bin-colour answer.
3. **Admin (Municipal Head)**  logs in with Admin ID + password.

---

## Pages (build one at a time)
- [x] Start page (role selector)
- [x] Citizen login
- [ ] Worker login
- [ ] Admin login
- [x] Scan page (AI classification - demo)
- [x] Chat page
- [ ] Worker Assist screen
- [ ] Report a bin
- [ ] Worker task list
- [ ] Admin dashboard

---

## Development Rules
- Build **one small task at a time**.
- Keep code **simple and well-commented** (students must explain it).
- Plain HTML + CSS + JavaScript (no heavy frameworks).
- Mobile-first design.

# Offline Verification Checklist (Phase 7)

Run on a clean machine with all networking disabled (cable unplugged / Wi-Fi off / VM with no NIC).
Record pass/fail, date, OS and app version for each item.

| # | Check | How | Pass when |
|---|---|---|---|
| 1 | App starts offline | Launch | Engine status becomes "Ready" |
| 2 | No network listener | `ss -ltnup` (Linux) / `netstat -ano` (Windows) while app runs | No socket owned by the app or its Python child |
| 3 | No outbound traffic | Packet capture (Wireshark) during a full workflow | Zero packets from the app |
| 4 | Renderer network blocked | e2e `security.spec.ts` | Requests to http(s) are cancelled |
| 5 | Model install from local folder | Install each package kind | Installed, verified; tampered file rejected |
| 6 | Import every format | WAV/MP3/M4A/FLAC/MP4 | Correct durations; corrupt file rejected with message |
| 7 | Live recording crash recovery | Kill the app while recording | Recording recovered at next start |
| 8 | Transcription AR / EN / mixed | Transcribe samples | Transcript produced; edits keep original text |
| 9 | 60-minute file | Transcribe a 60-min recording | Completes; memory below 8 GB |
| 10 | Noise reduction | Low/Medium/High | Enhanced file created; original unchanged (same SHA-256) |
| 11 | Speaker detection | 2-speaker sample | Speakers assigned; overlaps flagged |
| 12 | Roles | Suggest, confirm, override | Unconfirmed visibly marked |
| 13 | Topics and summaries | Analyse | Every statement cites segments |
| 14 | Reports A/B/C | Export AR-only, EN-only, mixed | Readable, text extractable, page numbers |
| 15 | Backup / restore | Export project, delete, restore | Identical recordings and transcripts |
| 16 | Job cancel | Cancel a running transcription | Job cancelled; no partial data |
| 17 | Spec §17 scenario | End-to-end | Passes with networking disabled |

Status: not yet executed (requires a clean machine; Windows run requires a Windows PC — roadmap §6 item 2).

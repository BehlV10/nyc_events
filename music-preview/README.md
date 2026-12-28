# Song previews

The 30-second song in a music event's details on nycfunevents.com. The page side is `preview()` in `event_panel.py`.

- **`worker.js`** (Cloudflare Worker `music-preview`, `GET /api/preview?title=...`) works out who's playing from the event's title and
  asks Apple's free iTunes Search API for a song of theirs. It's here because Apple sends an iPhone's own request to the Music app instead of answering it.
- **Wrong bands:** a song is only given when Apple's artist has exactly the name in the title. Tributes, karaoke, classes and
  themed parties get none. Two acts with the same name can't be told apart.
- **Usage:** one Worker request for each music event someone opens. Answers stay in Cloudflare's cache (3 days for a song, 1 day for none), which is
  free and isn't KV. Apple allows about 20 lookups a minute; past that the page shows no preview and the next visitor tries again.
- **Apple's terms** want its badge beside a preview: save it as `static/apple-music-badge.svg` (see `BADGE` in `event_panel.py`).
- Until it's deployed the details open as before, without a preview. The staging site uses the same Worker.

```bash
cd music-preview
npm test               # node --test
npx wrangler deploy    # worker and routes
```

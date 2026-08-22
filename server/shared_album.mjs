import { fetchImageUrls } from '@marcus5914/google-photos-album-image-url-fetch';

const albumUrl = process.argv[2];
if (!albumUrl) {
  console.error('Usage: node shared_album.mjs <shared-album-url>');
  process.exit(2);
}

try {
  // npm 1.1.0 accepts an AbortSignal as arg #2. The object-style options API
  // is newer than the currently published package, so use the stable 1-arg API.
  // Python enforces a bounded subprocess timeout around this helper.
  const items = (await fetchImageUrls(albumUrl)) ?? [];
  process.stdout.write(JSON.stringify(items));
} catch (err) {
  console.error(err?.stack || String(err));
  process.exit(1);
}

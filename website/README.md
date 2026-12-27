# Echo Echo website

A static site with no build step. `.github/workflows/pages.yml` publishes it to
GitHub Pages when a change under `website/` reaches `main`.

Preview it locally:

```sh
python3 -m http.server 8000 -d website
```

## Change the address

The canonical links, sitemap, social tags and `llms.txt` contain the full site
address. Update them all with:

```sh
python3 scripts/set-site-url.py https://your-domain.com
```

Then set the same domain in the repository under **Settings → Pages**, and add
the DNS records GitHub shows you.

## Assets

- Screenshots in `assets/img/` are renders of the real app with demo data.
- Mona Sans is used under the SIL Open Font License (`assets/fonts/OFL.txt`).
- Music in the demo video: "Before the Dawn" by Eugenio Mininni, Mixkit Music Free License.
- When you change a question in `index.html`, change it in the JSON-LD block and in `llms.txt` too.

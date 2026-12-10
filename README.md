# Kobo Manager (kobo-tui)

One terminal app for everything Kobo: get manga and books, manage the library, send files.

- **Manga** (1): browse/search MangaDex or Webtoons (`s` switches source), with cover art and details. `Enter` opens the chapter picker
  (mark with `Space`, `a` all new, `r` range, `l` language, `g` duplicate releases, `d`/`Enter` download).
- **Books** (2): search free ebooks from Project Gutenberg, Standard Ebooks, the Internet Archive (only items with an explicit open licence or public-domain mark) and Wikisource (`s` switches source).
  `Enter` downloads the EPUB to the books folder (default `~/Documents/Books`), `t` also sends it to the Kobo.
  Standard Ebooks are fetched as ready-made KEPUB; Gutenberg ones are converted by kepubify when sent.
- **Queue** (3): parallel downloads; each chapter becomes a CBZ with `ComicInfo.xml` in
  `<library>/<Series>/`. `c` cancel, `r` retry, `x` clear, `s` auto-send finished chapters to the Kobo.
- **Library** (4): your downloaded manga (CBZ, plus folders of images, which are zipped to CBZ on send).
  `s` send, `S` sync everything new, `u` fetch new chapters, `d` delete.
- **Send files** (5): browse the disk, stage any files/folders (or paste/drop paths), `t` to send.
  PDF/EPUB/CBZ/MOBI/TXT/images are copied; docx/odt/md/… become EPUB (pandoc); EPUB becomes KEPUB
  (kepubify); folders of images become CBZ.
- **Kobo** (6): device info, free space, browse/delete files on the device, transfer log.

**Following:** press `f` on a manga (Search, chapter picker or Library) to follow it, `F` in Search lists what you follow. Chapters out at the time you follow count as seen; later ones are "new". When the Kobo connects, a popup (`kobo-tui watch`, a user service) offers: download new chapters (and send them to the Kobo), open the app, or do nothing. Also `kobo-tui check|update|following` and `kobo-tui prompt`.

`m` mounts and `e` ejects the Kobo (udisks). Settings: `,`. Help: `?`.

CLI without the UI: `kobo-tui send FILE… [-d FOLDER] [-f]`, `kobo-tui sync`, `kobo-tui status`, `kobo-tui eject`.
Config: `~/.config/kobo-tui/config.toml`.

## Install

```bash
nix run github:IceCubeMaker/kobo-tui        # straight from the flake
nix profile install github:IceCubeMaker/kobo-tui
pip install .                                # textual, textual-image, pillow, httpx, tomli_w
```

The Nix package wraps the binary with `udisksctl`/`lsblk` (mount and eject
without root), `pandoc` (docx/odt/md → EPUB) and `kepubify` (EPUB → KEPUB) on
`PATH`. With pip those are left to you; the features that need them say so.

Mounting without root needs udisks2 + polkit on the host. On NixOS that is
`services.udisks2.enable = true;`.

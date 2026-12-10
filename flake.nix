# flake.nix
# kobo-tui ("Kobo Manager") — TUI to download manga/ebooks and send files to a
# Kobo e-reader. `nix run github:IceCubeMaker/kobo-tui`.
{
  description = "Kobo Manager — download manga and ebooks, send any file to a Kobo (TUI)";

  inputs.nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems = nixpkgs.lib.genAttrs systems;

      mkPackage =
        pkgs:
        let
          inherit (pkgs) lib;
          py = pkgs.python3Packages;
        in
        py.buildPythonApplication {
          pname = "kobo-tui";
          version = "0.1.0";
          pyproject = true;

          src = self;

          nativeBuildInputs = [
            py.setuptools
            pkgs.makeWrapper
          ];

          propagatedBuildInputs = [
            py.textual
            py.textual-image
            py.pillow
            py.httpx
            py.tomli-w
          ];

          # udisksctl/lsblk mount and eject the Kobo without root; pandoc turns
          # docx/odt/md/... into EPUB; kepubify turns EPUB into Kobo's KEPUB.
          postFixup = ''
            wrapProgram $out/bin/kobo-tui \
              --prefix PATH : ${
                lib.makeBinPath [
                  pkgs.udisks2
                  pkgs.util-linux
                  pkgs.systemd
                  pkgs.pandoc
                  pkgs.kepubify
                ]
              }
          '';

          doCheck = true;
          checkPhase = ''
            runHook preCheck
            ${pkgs.python3.interpreter} -m unittest discover -s tests
            runHook postCheck
          '';

          meta = {
            description = "Kobo manager TUI: get manga and books, send any file to a Kobo";
            mainProgram = "kobo-tui";
            license = lib.licenses.mit;
            platforms = lib.platforms.linux;
          };
        };
    in
    {
      packages = forAllSystems (
        system:
        let
          pkg = mkPackage nixpkgs.legacyPackages.${system};
        in
        {
          default = pkg;
          kobo-tui = pkg;
        }
      );

      apps = forAllSystems (system: {
        default = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/kobo-tui";
        };
      });

      checks = forAllSystems (system: {
        # The package's own checkPhase already runs the unit tests.
        default = self.packages.${system}.default;
      });

      devShells = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          py = pkgs.python3Packages;
        in
        {
          default = pkgs.mkShell {
            packages = [
              pkgs.python3
              py.textual
              py.textual-image
              py.pillow
              py.httpx
              py.tomli-w
              pkgs.pandoc
              pkgs.kepubify
            ];
          };
        }
      );

      formatter = forAllSystems (system: nixpkgs.legacyPackages.${system}.nixfmt-rfc-style);
    };
}

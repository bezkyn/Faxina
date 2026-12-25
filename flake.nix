{
  description = "Faxina: cuida do seu Linux e mostra tudo antes de apagar";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      # Só o x86_64 foi testado de verdade. O aarch64 fica aqui porque nada no pacote depende do processador.
      sistemas = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      paraCada = f: nixpkgs.lib.genAttrs sistemas (sistema: f nixpkgs.legacyPackages.${sistema});
    in
    {
      packages = paraCada (pkgs: rec {
        faxina = pkgs.callPackage ./nix/pacote.nix { };
        default = faxina;
      });

      devShells = paraCada (pkgs: {
        default = pkgs.mkShell {
          # Tudo o que o pacote usa, e as ferramentas de quem mexe no código.
          inputsFrom = [ self.packages.${pkgs.stdenv.hostPlatform.system}.default ];
          packages = with pkgs; [
            qpdf
            glib.dev # glib-compile-resources, para o ferramentas/juntar-icones.sh
            desktop-file-utils
            appstream
          ];
          # Sem o embrulho do pacote, o GTK não acha as próprias preferências.
          shellHook = ''
            export XDG_DATA_DIRS="$GSETTINGS_SCHEMAS_PATH''${XDG_DATA_DIRS:+:$XDG_DATA_DIRS}"
          '';
        };
      });

      formatter = paraCada (pkgs: pkgs.nixfmt-rfc-style);
    };
}

{
  description = "ocenv: opencode with a separate environment and server per workspace";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "aarch64-darwin"
        "x86_64-darwin"
        "aarch64-linux"
        "x86_64-linux"
      ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: {
        default = pkgs.buildGoModule {
          pname = "ocenv";
          version = self.shortRev or self.dirtyShortRev or "dev";
          src = self;
          subPackages = [ "cmd/ocenv" ];
          vendorHash = "sha256-pbA/AlBz3cQYRTMnQ/qBPcinYOKokrBLNhkbRTq54gE=";
          # The tests start servers on 127.0.0.1, which the macOS build sandbox may refuse;
          # CI runs them.
          doCheck = false;
          meta.mainProgram = "ocenv";
        };
      });
    };
}

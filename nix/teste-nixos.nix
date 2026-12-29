# O Faxina em um NixOS de verdade, em uma máquina virtual que some no fim.
faxina:
let
  # O mesmo pacote e o mesmo embrulho, abrindo o roteiro que clica nos botões.
  clicar = faxina.overrideAttrs (antes: {
    pname = "faxina-clicar";
    doCheck = false;
    postFixup =
      builtins.replaceStrings [ "$out/share/faxina/faxina.py" ] [ "/etc/clicar.py" ]
        antes.postFixup;
  });
in
{
  name = "faxina-nixos";

  nodes.maquina =
    { pkgs, ... }:
    {
      virtualisation = {
        memorySize = 2048;
        writableStore = true;
      };
      users.users.ana = {
        isNormalUser = true;
        uid = 1000;
      };
      environment.systemPackages = [
        faxina
        (pkgs.writeShellScriptBin "python3-faxina" ''exec ${pkgs.python3}/bin/python3 -B "$@"'')
        pkgs.figlet
        pkgs.xvfb-run
        pkgs.dbus
      ];
      fonts.packages = [ pkgs.dejavu_fonts ];
      security.polkit.enable = true;
      services.flatpak.enable = true;
      xdg.portal = {
        enable = true;
        extraPortals = [ pkgs.xdg-desktop-portal-gtk ];
        config.common.default = "*";
      };
      # A mesma biblioteca que o Faxina usa, para chamar a lógica sem abrir a janela.
      environment.etc."conferir.py".text = ''
        import os, sys
        sys.path.insert(0, "${faxina}/share/faxina")
        from faxina import fontes, instalador, lembrete, limpeza, nix, novaversao, orfas, pecas, sobras

        assert os.getuid() == 1000 and nix.base() and fontes.suportado()
        assert not (fontes.base_debian() or fontes.base_fedora() or fontes.base_arch())
        assert novaversao.forma() == novaversao.NIX
        assert lembrete.programa() == ["/run/current-system/sw/bin/faxina"], lembrete.programa()
        assert not nix.falta_reiniciar()
        # O nome da placa de vídeo e dos aparelhos vem de uma lista, que no NixOS não fica em /usr/share.
        assert "GeForce" in pecas.tabela("pci.ids", {("10de", "2504")}).get(("10de", "2504"), "")
        assert pecas.tabela("usb.ids", {("046d", "c52b")}).get("046d")
        apps, erros = fontes.listar_tudo()
        assert not erros, erros
        # O figlet veio da configuração. A pasta dele não é sobra em nenhuma das duas buscas.
        for c in (".config/figlet", ".config/saiu", ".var/app/org.exemplo.Saiu"):
            os.makedirs(os.path.expanduser(f"~/{c}"))
            with open(os.path.expanduser(f"~/{c}/a"), "w") as arq:
                arq.write("x")
        assert [o.id for o in orfas.procurar()] == ["org.exemplo.Saiu"], orfas.procurar()
        for nome, certo in (("figlet", 0), ("saiu", 1)):
            achadas = sobras.procurar(fontes.App(fontes.APPIMAGE, f"/home/ana/{nome}.AppImage", nome, nomes=[nome]), apps)
            assert len(achadas) == certo, (nome, achadas)
        assert limpeza.flatpaks_sem_uso(levantar=True) == []
        with open("/tmp/comando", "w") as arq:
            arq.write(limpeza.comando_raiz({c.id for c in limpeza.CATEGORIAS})[3])
        with open("/tmp/instalar", "w") as arq:
            arq.write(nix.aqui(instalador.INSTALAR_FLATPAK))
        print("tudo certo")
      '';
      # A limpeza do Nix, com o nix-daemon e uma conta comum. A máquina virtual tem a própria loja.
      environment.etc."limpar.py".text = ''
        import os, sys, time
        sys.path.insert(0, "${faxina}/share/faxina")
        from faxina import fontes, nix, verificacao

        assert nix.base() and fontes.suportado() and nix.disponivel() and nix.versao() >= nix.MINIMA
        assert os.getuid() == 1000
        r = nix.retratar()
        solto, aberto, sistema, novo = (open(f"/tmp/{n}").read().strip() for n in ("solto", "aberto", "sistema", "projeto"))
        assert solto in r.podem_sair, "o que ninguém usa tem que aparecer"
        assert novo not in r.podem_sair and sistema not in r.podem_sair
        # O programa é de outra conta: daqui não dá para ver que está aberto. Quem sabe é o Nix.
        assert aberto in r.podem_sair and r.sem_acesso
        vistos = {solto: r.podem_sair[solto], aberto: r.podem_sair[aberto]}
        passos = []
        f = nix.limpar(vistos, ao_andar=lambda a, b: passos.append((a, b)))
        assert (f.sairam, f.ficaram, f.exato) == ([solto], [aberto], True), f
        assert f.livre >= 5 * 10**6 and passos == [(1, 1)], (f.livre, passos)
        assert not os.path.exists(solto) and os.path.exists(aberto) and os.path.exists(novo)
        muitos = {c: n for c, n in nix.retratar().podem_sair.items() if c.endswith("-muitos")}
        assert len(muitos) == 400, len(muitos)
        comecou = []
        f = nix.limpar(muitos, lambda: bool(comecou), lambda a, b: comecou.append(a))
        existem = {c for c in muitos if os.path.exists(c)}
        print("cancelada:", f.parou, "saíram", len(f.sairam), "ficaram", len(f.ficaram))
        assert f.parou and f.sairam and f.ficaram and existem == set(f.ficaram) and not nix.quais_sairam(existem), (len(existem), len(f.ficaram))
        v = nix.versoes()
        assert [(x.perfil, x.numero, x.situacao) for x in v] == [("Sistema", 1, ["Em uso agora"])], v
        assert not nix.falta_reiniciar()
        print("tudo certo")
      '';
      # O caminho de quem usa: abre a tela, vê a lista e clica no botão vermelho, com o Nix de verdade.
      environment.etc."clicar.py".text = ''
        import os, subprocess, sys, time
        sys.path.insert(0, "${faxina}/share/faxina")
        from faxina import historico, janela as j
        from faxina.base import GLib, Gtk

        def guardar(nome):
            with open(f"/tmp/{nome}", "w") as arq:
                arq.write(nome)
            return subprocess.run(["nix-store", "--add", f"/tmp/{nome}"], check=True, capture_output=True, text=True).stdout.strip()

        def achar(peca, classe):
            if isinstance(peca, Gtk.Button) and peca.has_css_class(classe):
                return peca
            filho = peca.get_first_child()
            while filho:
                if achado := achar(filho, classe):
                    return achado
                filho = filho.get_next_sibling()

        def roteiro(janela):
            tela, avisos, erros = janela.telas["nix"], [], []
            janela.avisar = lambda texto, *a: avisos.append(texto)
            janela.mostrar_erro = lambda *a: erros.append(a)
            janela.abrir("nix")
            while not tela.retrato:
                yield
            vistos = set(tela.retrato.podem_sair)
            assert antes in vistos and aberto in vistos
            tela.revisar_.emit("clicked")
            yield
            depois = guardar("depois-da-revisao")
            achar(janela.get_visible_dialog(), "perigo").emit("clicked")
            assert janela.ocupado
            while tela.limpando or tela.lendo or not tela.retrato:
                yield
            assert not erros and not janela.ocupado, erros
            assert {c for c in vistos if os.path.exists(c)} == {aberto}, "só fica o que está aberto"
            assert os.path.exists(depois), "o que chegou depois da revisão tem que ficar"
            assert set(tela.retrato.podem_sair) == {aberto, depois}
            assert len(avisos) == 1 and avisos[0].endswith("1 pacote ficou."), avisos
            assert "do Nix" in str(historico.ler()), historico.ler()
            print("pelo botão:", len(vistos), "vistos.", avisos[0])

        antes, aberto = guardar("antes-da-revisao"), open("/tmp/aberto").read().strip()
        app, passos, limite = j.Aplicativo(), [], time.monotonic() + 90

        def passo():
            try:
                assert time.monotonic() < limite, "demorou demais"
                if not passos:
                    passos.append(roteiro(app.get_active_window()))
                next(passos[0])
                return True
            except StopIteration:
                app.deu_certo = True
            except BaseException:
                import traceback
                traceback.print_exc()
            app.quit()
            return False
        app.connect_after("activate", lambda *_: GLib.timeout_add(300, passo))
        app.run([])
        sys.exit(not getattr(app, "deu_certo", False))
      '';
    };

  testScript = ''
    maquina.wait_for_unit("multi-user.target")
    ana = "sudo -iu ana "
    tela_virtual = "env GDK_BACKEND=x11 GSK_RENDERER=cairo xvfb-run -s '-screen 0 1280x900x24' dbus-run-session -- "

    with subtest("Reconhece o NixOS e o que vem da configuração"):
        print(maquina.succeed(ana + "python3-faxina /etc/conferir.py"))

    with subtest("Os comandos com senha existem e funcionam"):
        maquina.succeed("mkdir -p /var/lib/systemd/coredump && touch /var/lib/systemd/coredump/core.teste")
        print(maquina.succeed("sh -c \"$(cat /tmp/comando)\" 2>&1"))
        maquina.succeed("test ! -e /var/lib/systemd/coredump/core.teste")

    with subtest("O roteiro do .flatpak baixado chega até o Flatpak"):
        maquina.succeed("echo estragado > /tmp/a.flatpak")
        saida = maquina.fail("sh -c \"$(cat /tmp/instalar)\" faxina /tmp/a.flatpak $(sha256sum /tmp/a.flatpak | cut -c1-64) 2>&1")
        print(saida)
        assert "error:" in saida and "not found" not in saida, saida

    maquina.succeed("readlink -f /run/current-system > /tmp/sistema")
    # O primeiro início da máquina virtual não cria um perfil: cria aqui, como a instalação faria.
    maquina.succeed("nix-env -p /nix/var/nix/profiles/system --set $(cat /tmp/sistema)")
    maquina.succeed("head -c 6000000 /dev/urandom > /tmp/a && nix-store --add /tmp/a > /tmp/solto")
    # Um programa do administrador, que a conta comum não enxerga, usando algo que nada mais segura.
    maquina.succeed("head -c 2000000 /dev/urandom > /tmp/b && nix-store --add /tmp/b > /tmp/aberto")
    maquina.succeed("systemd-run --unit=aberto --setenv=USA=$(cat /tmp/aberto) sleep 1000")
    maquina.succeed("head -c 1000 /dev/urandom > /tmp/p && nix-store --add /tmp/p > /tmp/projeto")
    maquina.succeed(ana + "nix-store --add-root /home/ana/result -r $(cat /tmp/projeto)")
    maquina.succeed("mkdir -p /tmp/modelo && touch /tmp/modelo/{1..150}; for i in $(seq 400); do mkdir -p /tmp/m/$i; cp -r /tmp/modelo /tmp/m/$i/muitos; echo $i > /tmp/m/$i/muitos/1; done; nix-store --add /tmp/m/*/muitos")
    maquina.succeed("chmod 644 /tmp/solto /tmp/aberto /tmp/sistema /tmp/projeto")

    with subtest("A limpeza tira só o que foi visto e ninguém usa"):
        print(maquina.succeed(ana + "python3-faxina /etc/limpar.py"))

    with subtest("O botão da tela Nix apaga o que a pessoa viu, e só"):
        print(maquina.succeed(ana + tela_virtual + "${clicar}/bin/faxina 2>&1"))

    with subtest("Sem o serviço do Nix, explica em vez de quebrar"):
        maquina.succeed("systemctl stop nix-daemon.socket nix-daemon.service")
        saida = maquina.fail(ana + "python3-faxina -c 'import sys; sys.path.insert(0, \"${faxina}/share/faxina\"); from faxina import nix; nix.retratar()' 2>&1")
        assert "nix-daemon está ligado" in saida, saida
        maquina.succeed("systemctl start nix-daemon.socket")

    with subtest("Todas as telas abrem"):
        saida = maquina.succeed(ana + "env FAXINA_TELAS=/tmp/telas " + tela_virtual + "faxina --autoteste 2>&1")
        print(saida)
        maquina.succeed("test -s /tmp/telas/limpeza.png && test -s /tmp/telas/servicos.png && test -s /tmp/telas/nix.png")
        maquina.fail("test -e /tmp/telas/repositorios.png")
        maquina.copy_from_machine("/tmp/telas")
  '';
}

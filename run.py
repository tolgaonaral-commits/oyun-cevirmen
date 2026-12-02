import sys

if __name__ == "__main__":
    if "--apply-update" in sys.argv:
        # Güncelleme adımı: Qt'yi hiç yüklemeden dosyaları kopyalayıp uygulamayı yeniden açar
        from app.selfupdate import apply_update
        sys.exit(apply_update(sys.argv))
    from app.main import main
    sys.exit(main())

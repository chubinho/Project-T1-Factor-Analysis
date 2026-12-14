# Сертификаты для API МАИ

`russian-trusted.pem` содержит публичные Russian Trusted Root CA и Russian Trusted Sub CA,
полученные 14.12.2026 из официального источника:

- https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt
- https://gu-st.ru/content/lending/russian_trusted_sub_ca_pem.crt

Пакет подключается только к HTTPS-клиенту API при запуске с `--ca-file`.
Системное хранилище не изменяется. Стандартные доверенные CA сохраняются;
проверки цепочки сертификатов и имени сервера остаются включёнными.
При обновлении сертификатов замените пакет официальными сертификатами,
а не отключайте проверку TLS.

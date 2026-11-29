---
tipo: canal_retirado
proyecto: Cuadra
modulo: telegram
estado: retirado (2026-11-29)
tags: [telegram, bot-api, retirado]
---

# 07 — Bot de Telegram (retirado)

El **Bot API de Telegram ya no forma parte del producto**. Telegram no permite
el uso que Cuadra necesita (grupos, administración, inicio de chat con TCP), así
que el único canal conversacional es el **userbot** de Telethon, con el
**operador humano** como respaldo cuando el userbot cae o no puede responder.

- Guía vigente del canal: `08_telegram_userbot.md`.
- Decisión y alcance: `00_decisiones.md` §17.
- Código retirado: `channels/telegram.py`, `CUADRA_TELEGRAM_TOKEN` y
  `CUADRA_TELEGRAM_ENABLED`.
- Migración: `025_single_userbot.sql` reescribe conversaciones y grupos a
  `userbot`.

Este documento se conserva solo como referencia histórica; no lo uses para
configurar nada.

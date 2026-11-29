-- 025: single Telegram channel (userbot only).
--
-- The Bot API channel is retired: Telegram does not allow the group/admin use
-- Cuadra needs, and the product keeps one conversational account (the
-- operator's userbot) plus manual operator messages. Existing rows are
-- rewritten so no conversation or broadcast keeps pointing at the removed
-- adapter.

UPDATE conversations
   SET identity = 'userbot'
 WHERE identity IS NULL OR identity <> 'userbot';

UPDATE broadcast_groups
   SET sender = 'userbot'
 WHERE sender IS NULL OR sender <> 'userbot';

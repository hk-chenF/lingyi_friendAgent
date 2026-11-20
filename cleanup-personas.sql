-- 一次性清理：删除已从 DEFAULT_PERSONAS（backend/app/core/prompts/templates.py）
-- 移除的旧种子人设，以及和它们的测试会话。
--
-- 用法（CMD，项目根目录下执行）：
--   docker exec -i ai-companion-postgres psql -U ai_companion -d ai_companion < cleanup-personas.sql
--
-- 说明：
-- - conversations.persona_id 外键是 RESTRICT，必须先删会话再删人设；
-- - 消息 / 滚动摘要 / 向量切片随会话级联删除，LLM 调用日志的引用会置空；
-- - 执行完刷新页面即可，无需重启后端（GET /personas 每次都直读数据库）。

DELETE FROM conversations
 WHERE persona_id IN (SELECT id FROM personas WHERE name IN ('小满', '阿哲'));

DELETE FROM personas WHERE name IN ('小满', '阿哲');

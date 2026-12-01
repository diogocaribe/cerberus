-- Extração (SQL Server): vínculos dos Autos de Infração com os clientes.
-- Num auto, gerador_acao = 0 é o autuado; gerador_acao = 1, quem gerou o processo
-- (o cliente "CRA"). Quase todo auto tem um de cada; alguns têm dois autuados.
SELECT
    pc.processo_id,
    pc.cliente_id,
    pc.gerador_acao
FROM PROCESSO_CLIENTE pc
JOIN PROCESSO p ON p.processo_id = pc.processo_id
WHERE p.tipo_processo_id IN ('0022','0025','0017','0226','0224','0016','0024','0023')
  AND ISNULL(p.excluido, 0) = 0

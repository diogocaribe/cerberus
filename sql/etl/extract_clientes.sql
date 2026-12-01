-- Extração (SQL Server): os clientes ligados aos Autos de Infração.
-- CPF e CNPJ vão como estão; a validação é feita no Postgres
-- (auto_infracao.sincronizar_autuados).
SELECT
    c.cliente_id,
    c.cliente,
    c.cpf,
    c.cnpj,
    c.rg,
    c.denunciante,
    c.excluido
FROM CLIENTE c
WHERE c.cliente_id IN (
    SELECT pc.cliente_id
    FROM PROCESSO_CLIENTE pc
    JOIN PROCESSO p ON p.processo_id = pc.processo_id
    WHERE p.tipo_processo_id IN ('0022','0025','0017','0226','0224','0016','0024','0023')
      AND ISNULL(p.excluido, 0) = 0
)

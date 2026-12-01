-- Extração (SQL Server): todos os Autos de Infração não excluídos.
-- MUNICIPIO é chaveado por (uf_id, municipio_id); processos sem uf_id são da BA.
SELECT
    p.processo_id,
    p.numero,
    tp.sigla_tipo,
    CASE tp.sigla_tipo
        WHEN 'AIDP' THEN 'Auto de Infração de Destruição ou Inutilização de Produtos'
        WHEN 'AIDF' THEN 'Auto de Infração de Destruição de Fornos para Produção de Carvão Vegetal'
        ELSE tp.tipo_processo
    END AS tipo_auto,
    p.data_formacao,
    p.descricao,
    ISNULL(p.uf_id, 'BA') AS uf,
    p.municipio_id,
    m.municipio,
    NULLIF(m.codigo_ibge, '0') AS codigo_ibge,
    ps.num_procedimento_sei,
    STUFF(STUFF(STUFF(STUFF(ps.num_procedimento_sei, 19, 0, '-'), 12, 0, '.'), 8, 0, '.'), 4, 0, '.') AS numero_sei,
    ps.link_sei,
    doc.documento_sei_id,
    doc.qtd_documentos_sei,
    ai.emitido,
    ai.fundamento_legal,
    ai.disposicao_infringida,
    ai.texto_auto_infracao
FROM PROCESSO p
JOIN TIPO_PROCESSO tp      ON tp.tipo_processo_id = p.tipo_processo_id
LEFT JOIN MUNICIPIO m      ON m.municipio_id = p.municipio_id AND m.uf_id = ISNULL(p.uf_id, 'BA')
LEFT JOIN AUTO_INFRACAO ai ON ai.processo_id = p.processo_id
LEFT JOIN PROCESSO_SEI ps  ON ps.processo_id = p.processo_id
OUTER APPLY (
    SELECT
        (SELECT TOP 1 d.documento_sei_id
           FROM DOCUMENTO_SEI d
          WHERE d.processo_id = p.processo_id AND d.tipo = 'auto_infracao'
          ORDER BY CAST(d.documento_sei_id AS bigint) DESC) AS documento_sei_id,
        (SELECT COUNT(*) FROM DOCUMENTO_SEI d
          WHERE d.processo_id = p.processo_id)               AS qtd_documentos_sei
) doc
WHERE p.tipo_processo_id IN ('0022','0025','0017','0226','0224','0016','0024','0023')
  AND ISNULL(p.excluido, 0) = 0

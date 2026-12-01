-- Extração (SQL Server): coordenadas ativas ligadas aos Autos de Infração.
SELECT
    c.coordenadas_id,
    c.processo_id,
    c.latitude,
    c.longitude
FROM COORDENADAS c
JOIN PROCESSO p ON p.processo_id = c.processo_id
WHERE p.tipo_processo_id IN ('0022','0025','0017','0226','0224','0016','0024','0023')
  AND ISNULL(p.excluido, 0) = 0
  AND ISNULL(c.excluido, 0) = 0

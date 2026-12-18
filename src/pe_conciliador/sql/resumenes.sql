-- Consultas de resumen. Cada bloque empieza con "-- name: <nombre>".
-- Parámetros con nombre: :corrida (y :corrida_a / :corrida_b para comparar).

-- name: corrida
SELECT id, inicio, fin, archivo_movimientos, archivo_referencia, sha256_movimientos,
       sha256_referencia, version_reglas, estado, total_movimientos, total_hallazgos
FROM corridas WHERE id = :corrida;

-- name: hallazgos_por_regla
SELECT regla, severidad, COUNT(*) AS cantidad
FROM hallazgos
WHERE corrida_id = :corrida
GROUP BY regla, severidad
ORDER BY CASE severidad WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END, cantidad DESC, regla;

-- name: hallazgos_por_severidad
SELECT severidad, COUNT(*) AS cantidad
FROM hallazgos
WHERE corrida_id = :corrida
GROUP BY severidad
ORDER BY CASE severidad WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END;

-- name: movimientos_por_moneda
SELECT m.moneda,
       COUNT(*) AS movimientos,
       ROUND(SUM(CAST(m.monto AS REAL)), 2) AS monto_neto,
       SUM(EXISTS (SELECT 1 FROM hallazgos h
                   WHERE h.movimiento_id = m.id AND h.severidad IN ('alta', 'media'))) AS con_hallazgos
FROM movimientos m
WHERE m.corrida_id = :corrida
GROUP BY m.moneda
ORDER BY m.moneda;

-- name: contrapartes_con_mas_hallazgos
SELECT m.contraparte_norm AS contraparte, COUNT(*) AS hallazgos
FROM hallazgos h
JOIN movimientos m ON m.id = h.movimiento_id
WHERE h.corrida_id = :corrida AND h.severidad IN ('alta', 'media')
GROUP BY m.contraparte_norm
ORDER BY hallazgos DESC, contraparte
LIMIT 10;

-- name: comparar_corridas
SELECT regla,
       SUM(corrida_id = :corrida_a) AS en_a,
       SUM(corrida_id = :corrida_b) AS en_b
FROM hallazgos
WHERE corrida_id IN (:corrida_a, :corrida_b)
GROUP BY regla
ORDER BY regla;

-- name: detalle_hallazgos
SELECT h.corrida_id, h.regla, h.severidad, m.linea_origen, m.id_origen, m.fecha_emision,
       m.contraparte, m.moneda, m.monto, m.monto_pen,
       CASE WHEN m.serie <> '' THEN m.serie || '-' || m.numero ELSE '' END AS serie_numero,
       h.lineas_relacionadas, h.clave, h.detalle
FROM hallazgos h
JOIN movimientos m ON m.id = h.movimiento_id
WHERE h.corrida_id = :corrida
ORDER BY CASE h.severidad WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END, m.linea_origen, h.regla;

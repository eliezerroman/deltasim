# DeltaSim · visão geral em português

O DeltaSim testa agentes de decisão (heurísticas, RL, LLMs) numa rede O-RAN
simulada com computação de borda, antes de levar a hipótese a um testbed real.
O diferencial é o **Δ, o custo de decidir**: o tempo e a energia que o agente
gasta numa decisão vêm do perfil do hardware onde ele roda e são aplicados no
tempo simulado. Um agente lento num dispositivo fraco age mais tarde, com
informação mais velha, como aconteceria em campo.

O ns-3 (ns-O-RAN) e o Python se alternam a cada período de controle T: o ns-3
grava os KPMs e para; o Python lê, consulta os agentes e devolve as ações.

- Começo rápido: [README](../../README.md) (em inglês).
- Primeiro experimento: [tutorial 01](../tutorials/01-first-experiment.md).
- Um agente sem ns-3, em poucos minutos: [tutorial 02](../tutorials/02-agent-without-ns3.md).
- Por que é assim: [ADR-0001](../adr/0001-structural-decisions.md).

A documentação completa é em inglês, para alcançar grupos de outros países.
Perguntas em português são bem-vindas nas Discussions do GitHub.

# DeltaSim · visão geral em português

O DeltaSim testa agentes de decisão (heurísticas, RL, LLMs) numa rede O-RAN
simulada com computação de borda, antes de levar a hipótese a um testbed real.
O diferencial é o **Δ, o custo de decidir**: o tempo e a energia que o agente
gasta numa decisão vêm do perfil do hardware onde ele roda e são aplicados no
tempo simulado. Um agente lento num dispositivo fraco age mais tarde, com
informação mais velha, como aconteceria em campo.

O ns-3 (ns-O-RAN) e o Python se alternam a cada período de controle T
(100 ms): o ns-3 grava os relatórios de KPM e para; o Python lê, monta a
observação, consulta os agentes e devolve as ações, que o ns-3 aplica cada uma
no seu próprio instante simulado.

## O que já funciona (v0.4.0)

- **Cenário A**: uma célula LTE e uma NR, UEs em caminhada aleatória, com o
  tráfego de descida de cada UE dividido entre LTE e NR.
- **Observação tipada**: `obs.ues[imsi]` traz o SINR do NR, o buffer, os
  pacotes e o atraso de cada UE, em unidades comuns.
- **Ações no instante certo**: `SetLteSplit` muda a divisão LTE/NR de um UE;
  o ns-3 aplica a ação no instante calculado e registra quando aplicou.
- **Degradações**: ruído, quantização, perda e atraso das observações, e
  atraso das ações, como plugins configurados em YAML.
- **Modelo de tempo**: atraso da observação, tempo de decisão do agente (Δ) e
  atraso da ação somam-se ao instante em que a ação vale.
- **xApp heurístico** (`sinr-threshold`): manda o tráfego de um UE pelo LTE
  enquanto o SINR do NR está baixo, com histerese.
- **Replay**: um agente pode ser escrito e testado sobre uma execução gravada,
  só com Python, sem ns-3 nem Docker.
- **Registros**: cada execução guarda o que os agentes viram ao lado da
  verdade, cada ação com o instante em que valeu, e o que os UEs receberam.

- **Borda e offloading** (F2): as tarefas dos UEs rodam no próprio UE, num
  host MEC ou na nuvem. O ns-3 leva cada tarefa e o resultado por TCP, e o
  SimPy executa as tarefas com perfis de hardware em YAML, cada valor com a
  sua fonte ([tutorial 03](../tutorials/03-edge-offloading.md)).
- **Dois modos de posicionamento**: por política, por UE (`SetPlacement`), ou
  tarefa a tarefa, na chegada (`PlaceTask`), com o estado da borda em
  `obs.edge`; o agente `greedy-latency` é a linha de base por tarefa.
- **Registros da borda**: cada tarefa com a latência por parte e a energia
  (`tasks.csv`), cada nó com a sua carga (`edge_state.csv`).

- **Agentes LLM** (F3): um rApp que pergunta a um LLM o split LTE/NR ou o
  destino das tarefas de cada UE, e um agente no dispositivo que pergunta onde
  roda cada tarefa. Cada decisão leva o tempo simulado das suas chamadas num
  perfil de hardware (Δ a partir dos tokens), e as respostas são gravadas uma
  vez e reproduzidas sem servidor. Sombras repetem a pergunta do agente, sem
  agir: com a observação verdadeira quando a decisão entra em vigor, ou com
  outro modelo ([agentes](../reference/agents.md#llm-agents), em inglês).
  Aqui, "rApp" nomeia o laço de decisão (mais longo que 1 s, na nuvem ou no
  MEC), não as interfaces: as ações chegam direto ao ns-3 e ao modelo da
  borda, sem política A1 nem xApp no caminho. Os experimentos medem o custo
  de um laço de decisão lento, não uma implantação O-RAN.

- **Cenário B** (F3): a rede do cenário A com um MEC e uma nuvem, o rApp LLM
  num dos dois ou um agente em cada UE, e enlaces com atrasos medidos em 5G.
  O tutorial 04 reproduz uma execução a partir de um cache pequeno, sem GPU e
  sem servidor ([tutorial 04](../tutorials/04-scenario-b-from-the-cache.md),
  em inglês).

- **Varreduras** (F4): `deltasim sweep` roda um experimento em todas as
  combinações de alguns parâmetros e sementes, várias execuções ao mesmo
  tempo, e retoma de onde parou depois de um Ctrl-C ou de uma queda;
  `deltasim collect` junta os resultados numa tabela só
  ([how-to](../how-to/run-a-sweep.md), em inglês).

O gate G3 passou em 2026-12-28: as 12 execuções dos agentes LLM, gravadas
uma vez e reproduzidas sem servidor, com cada decisão conferida pelo modelo
de tempo ([estudo](../../studies/f3-gate/README.md), em inglês). As respostas
gravadas estão no Zenodo
([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608)), e um
how-to mostra como reproduzir uma figura a partir delas
([how-to](../how-to/reproduce-scenario-b-from-the-cache.md), em inglês). O
autor reproduziu essa figura na própria máquina, sem GPU, em 17,7 minutos.
Com a versão 0.4.0, a fase F3 está concluída; o cenário C (F4) vem a seguir
([ROADMAP](../../ROADMAP.md), em inglês).

## Por onde começar

- Começo rápido: [README](../../README.md) (em inglês).
- Primeiro experimento: [tutorial 01](../tutorials/01-first-experiment.md).
- Um agente sem ns-3, em poucos minutos: [tutorial 02](../tutorials/02-agent-without-ns3.md).
- Tarefas na borda (offloading): [tutorial 03](../tutorials/03-edge-offloading.md).
- Agentes LLM a partir de um cache, sem GPU: [tutorial 04](../tutorials/04-scenario-b-from-the-cache.md).
- Um perfil de hardware novo: [how-to](../how-to/add-a-hardware-profile.md).
- Uma varredura de parâmetros numa máquina com vários núcleos: [how-to](../how-to/run-a-sweep.md).
- Como as peças se encaixam: [arquitetura](../explanation/architecture.md) e
  [modelo de tempo](../explanation/time-model.md).
- Por que é assim: [ADR-0001](../adr/0001-structural-decisions.md).

A documentação completa é em inglês, para alcançar grupos de outros países.
Perguntas em português são bem-vindas nas Discussions do GitHub.

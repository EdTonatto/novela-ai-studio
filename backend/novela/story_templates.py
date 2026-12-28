"""Original, finite editorial story starters. Local generation is not an LLM."""
from .models import Story
import math

# Every beat is first-person narration, with independent, original rules and payoffs.
TEMPLATES={
 "holiday":{
  "title":"O último minuto da festa","theme":"feriados e família",
  "rule":"Cada embrulho rasgado tira um minuto do relógio da festa.",
  "new_rule":"Presentes entregues sem rasgar o embrulho não roubam minutos.",
  "synopsis":"Uma criança tenta salvar o tempo da festa com o pai, descobrindo que a regra pune o papel rasgado, não o carinho.",
  "other":"Papai","role":"pai","character_visual":"Adulto com camiseta verde",
  "texts":[
   "Nessa cidade, presentes roubam minutos.",
   "Vi meu primo abrir um carrinho. Sumiu um minuto!",
   "Minha tia rasgou três embrulhos. O relógio correu!",
   "Vi um bebê rasgar papel. Até isso contou!",
   "Ganhei um biscoito sem papel. O relógio nem mexeu.",
   "Na véspera do feriado, meu pai chegou atrasado. Ele só tinha aquela noite comigo antes de trabalhar de novo. A sala estava cheia de presentes. Quando percebi que o relógio já marcava pouco tempo, pedi que ninguém abrisse mais nada. Mas as crianças estavam tão animadas que eu não consegui impedir.",
   "Primeiro, escondi minhas próprias caixas debaixo da cama. Achei que isso salvaria a festa. Quando voltei, ouvi mais cinco papéis rasgando na sala. O relógio pulou cinco minutos. Eu tinha escondido os meus presentes, mas não podia decidir pelos outros.",
   "Depois, coloquei uma cesta perto da árvore e convenci meus primos a guardar os embrulhos para amanhã. Funcionou por um instante. Então chegou uma visita com uma caixa surpresa. Todo mundo se juntou para abrir. Quando olhei para meu pai, ele já estava pegando a mochila de trabalho.",
   "Por fim, juntei papelão, fita e uma caixa enorme. Coloquei todos os presentes que restavam dentro dela. Se abríssemos uma caixa só, perderíamos apenas um minuto, pensei. Mas a caixa rasgou, e cada pacote dentro dela continuava embrulhado. Eu achei que tinha estragado nossa última chance.",
   "Foi quando achei o biscoito que ganhei de manhã. Lembrei que não tinha papel nenhum! O relógio cobrava quando um embrulho rasgava, não quando alguém recebia um presente. Eu desatei as fitas e retirei o papel inteiro.",
   "Entreguei meu desenho ao meu pai sem embrulhar. O relógio ficou parado. Ensinei todos a desatar as fitas e tirar o papel inteiro. A partir daquela noite, descobrimos uma nova regra: presentes sem embrulho rasgado não roubam minutos. Ainda tivemos tempo para comer juntos. Meu pai pendurou meu desenho na parede, me abraçou, e eu sorri. Naquela festa, meu maior presente foi ter mais um pouquinho de tempo com ele."
  ],
  "locations":["Casa","Casa","Casa","Casa","Casa","Casa","Quarto","Casa","Casa","Cozinha","Casa"],
  "visual":["Close na criança e relógio com presentes","Carrinho e relógio avançam","Três presentes abertos","Papel rasgado e relógio","Biscoito sem embrulho, relógio imóvel","Pai chega; relógio e presentes; criança preocupada","Criança esconde caixas","Cesta perto da árvore, pai preocupado","Caixa grande rasga; relógio avança","Close no biscoito e papel intacto","Criança entrega desenho, abraça pai; close no rosto em luz quente"],
  "mechanism":"O gatilho é rasgar o papel de embrulho, não receber um presente; desatar fitas e dar objetos sem rasgar o papel não aciona a regra.",
 },
 "friendship":{
  "title":"A ponte que faltava","theme":"amizade e reconciliação",
  "rule":"Cada pedido de desculpas dito em voz alta cria uma pedra na ponte da amizade; pedras falsas desaparecem.",
  "new_rule":"Uma desculpa sincera acompanhada de reparação cria pedras que permanecem.",
  "synopsis":"Uma criança tenta atravessar a ponte para encontrar a melhor amiga depois de quebrar um brinquedo querido.",
  "other":"Bia","role":"melhor amiga","character_visual":"Criança com camiseta rosa e cabelo cacheado",
  "texts":[
   "Nessa cidade, desculpas viram pontes.",
   "Vi dois irmãos brigarem. Uma desculpa criou uma pedra.",
   "Meu primo fingiu pedir desculpas. A pedra sumiu!",
   "Uma moça devolveu um livro. A pedra ficou brilhando.",
   "Vi uma professora se desculpar. Duas amigas atravessaram juntas.",
   "Minha melhor amiga, Bia, tinha me emprestado seu carrinho de madeira. Eu corri com ele e quebrei uma roda. Fiquei com vergonha e disse que não tinha sido eu. Na hora, nossa ponte perdeu uma pedra. Bia foi para o outro lado do riacho, e eu fiquei sozinho.",
   "Primeiro, gritei desculpa bem alto, porque achei que o volume fazia uma pedra maior. Uma pedra enorme apareceu. Dei dois passos, mas ela sumiu antes de eu chegar perto de Bia. Voltei correndo. Eu ainda não tinha contado a verdade.",
   "Depois, escrevi desculpa em dezenas de cartazes e pedi aos meus colegas que lessem comigo. A ponte se encheu de pedras por um segundo. Quando Bia perguntou quem tinha quebrado o carrinho, eu abaixei a cabeça. Uma por uma, as pedras caíram na água.",
   "Por fim, passei a tarde inteira juntando pedaços de madeira para construir outra ponte. Pedi ajuda, desenhei um mapa e carreguei tábuas. Quando terminei, percebi que Bia não precisava de uma ponte nova. Ela ainda olhava para o carrinho quebrado que eu tinha deixado escondido.",
   "Lembrei da moça que tinha devolvido o livro. A pedra dela continuava brilhando. Não era a palavra sozinha que sustentava a ponte. Era o que vinha depois. Peguei a roda quebrada e contei tudo.",
   "Disse que tinha sido eu, que sentia muito e que queria consertar o carrinho com ela. Bia me ouviu. Enquanto encaixávamos a roda, uma pedra apareceu e ficou brilhando. Aprendemos a nova regra: quando uma desculpa vem com verdade e reparação, a ponte fica de pé. Atravessei devagar. Bia me deu a mão e começamos a brincar outra vez. Eu sorri, porque não tinha ganhado apenas uma ponte. Tinha recuperado minha amiga."
  ],
  "locations":["Parque","Casa","Rua","Escola","Escola","Parque","Parque","Escola","Parque","Parque","Parque"],
  "visual":["Criança diante de ponte de pedras","Irmãos, pedra aparecendo","Pedra desaparece","Livro devolvido, pedra brilhante","Duas amigas atravessam","Roda quebrada, amiga triste, ponte com lacuna","Pedra grande desaparece","Cartazes, pedras caem","Tábuas e brinquedo escondido","Criança segura roda e encara amiga","Conserto do brinquedo, mãos juntas, rosto iluminado"],
  "mechanism":"A fala cria a pedra provisória; sinceridade e ação de reparação sustentam a ponte. A cena do livro antecipa a solução.",
 },
 "family":{
  "title":"O brilho que meu irmão perdeu","theme":"família e autoestima",
  "rule":"Cada elogio cria uma estrela sobre quem o recebe, mas as estrelas vazias desaparecem.",
  "new_rule":"Elogios que reconhecem algo verdadeiro também podem nascer de um agradecimento e manter a estrela acesa.",
  "synopsis":"Uma criança tenta trazer de volta o brilho do irmão mais velho depois que ele perde a confiança.",
  "other":"Tomás","role":"irmão","character_visual":"Criança mais velha com camiseta amarela",
  "texts":[
   "Nessa cidade, elogios viram estrelas.",
   "Chamei meu amigo de rápido. Uma estrela apareceu!",
   "Um vizinho elogiou seu gato. Três estrelas piscaram!",
   "Vi um elogio falso virar poeira bem depressa.",
   "Agradeci uma ajuda. Uma estrelinha ficou acesa.",
   "Meu irmão Tomás ia tocar música na festa da escola. Treinou tanto que eu ouvia as notas do meu quarto. Mas ele errou na apresentação e algumas crianças riram. Depois disso, suas estrelas desapareceram. Ele colocou o instrumento na caixa e disse que nunca mais queria tocar.",
   "Primeiro, entrei no quarto dele e falei que ele era o melhor músico do mundo. Uma estrela apareceu no mesmo instante. Mas Tomás perguntou se eu realmente achava aquilo. Eu sabia que estava exagerando. A estrela apagou, e ele fechou a caixa outra vez.",
   "Depois, pedi aos meus amigos que escrevessem elogios em papéis coloridos. Fizemos um mural enorme na sala. Tomás leu cada bilhete. Alguns nem sabiam que música ele tinha tocado. As estrelas surgiram e sumiram. Eu fiquei triste porque meu mural não conseguia dizer o que eu realmente sentia.",
   "Por fim, preparei uma apresentação inteira no quintal. Fiz um palco de caixas, desenhei cartazes e pedi para todo mundo bater palmas. Tomás chegou, olhou para o palco e ficou mais nervoso. Percebi que eu estava tentando fazer ele provar alguma coisa, quando só queria que se sentisse amado.",
   "Lembrei daquela estrela que nasceu quando agradeci uma ajuda. Então olhei para meu irmão e contei que, nas noites em que eu tinha medo, a música dele me fazia sentir seguro. Uma estrela apareceu sem apagar.",
   "Tomás sorriu e abriu a caixa. Ele tocou uma música bem baixinho, só para mim. Não precisava de plateia. Eu descobri que um elogio verdadeiro podia ser um agradecimento por algo pequeno. Essa virou nossa nova regra. Em vez de pedir que ele fosse o melhor, eu passei a dizer o que amava nele. No dia seguinte, tocamos juntos no quintal. Vi o rosto dele brilhar, e o meu também."
  ],
  "locations":["Rua","Parque","Rua","Escola","Casa","Escola","Quarto","Casa","Casa","Casa","Casa"],
  "visual":["Estrelas surgem sobre criança","Amigo recebe estrela","Gato e estrelas","Estrela vira poeira","Agradecimento e pequena estrela","Irmão guarda instrumento","Estrela apaga","Mural de bilhetes","Palco de caixas e irmão nervoso","Close dos irmãos, estrela acesa","Irmãos tocam juntos, luz dourada no rosto"],
  "mechanism":"Uma frase elogiosa cria brilho temporário; reconhecer um fato verdadeiro, inclusive por agradecimento, sustenta o brilho.",
 },
 "memory":{
  "title":"A lembrança que não cabia na caixa","theme":"perda, memória e família",
  "rule":"Cada lembrança contada gera uma pequena luz; se ninguém a escuta, a luz se apaga.",
  "new_rule":"Uma lembrança compartilhada com quem a acolhe ilumina novas histórias.",
  "synopsis":"Uma criança sente saudade do avô e tenta guardar sua luz, até perceber que compartilhar histórias mantém a memória viva.",
  "other":"Mamãe","role":"mãe","character_visual":"Adulta com cabelo castanho longo e blusa azul",
  "texts":[
   "Nessa cidade, lembranças viram luz.",
   "Vi minha tia contar uma história. Nasceu uma luz.",
   "Meu primo falou sozinho. A luz sumiu!",
   "Uma avó contou uma aventura. Todos ganharam luzes.",
   "Vi dois amigos trocarem histórias. O quarto iluminou!",
   "Depois que meu avô morreu, seu banco no parque ficou vazio. Eu sentia falta das histórias que ele me contava. Quando tentei lembrar de uma delas sozinho, uma luz apareceu na minha mão e logo desapareceu. Achei que, se ela apagasse, eu também esqueceria dele.",
   "Primeiro, peguei um pote e tentei guardar cada luz enquanto falava. Fechei a tampa bem rápido. Quando abri, o pote estava vazio. Eu contei mais uma história, mas a luz desapareceu de novo. Fiquei com medo de perder até as coisas pequenas.",
   "Depois, escrevi todas as palavras de que me lembrava em um caderno. Fiz desenhos do banco, do chapéu e da bicicleta do meu avô. Coloquei o caderno em uma caixa. À noite, contei outra lembrança bem baixinho, mas ninguém estava ali para ouvir. A luz apagou outra vez.",
   "Por fim, levei a caixa até o parque e montei uma exposição inteira ao lado do banco. Esperei que alguma luz aparecesse sozinha. Começou a ventar, e meus desenhos caíram. Minha mãe veio me ajudar. Ela sentou no banco e perguntou qual era a história por trás de cada desenho.",
   "Comecei a contar uma lembrança que eu achava pequena: meu avô sempre errava o nome das flores. Minha mãe riu com carinho e contou uma história dela. Duas luzes apareceram. Nenhuma apagou enquanto conversávamos.",
   "Entendi que eu não precisava prender as luzes dentro de uma caixa. Elas apareciam quando alguém acolhia nossas lembranças. Essa virou nossa nova regra. Convidei minha família para contar histórias no parque. Cada pessoa trouxe uma memória diferente. Eu ainda sentia saudade, mas agora tinha histórias novas para guardar. Minha mãe me abraçou. Olhei para todas aquelas luzes e sorri, sabendo que o amor do meu avô continuava comigo."
  ],
  "locations":["Casa","Casa","Quarto","Parque","Casa","Parque","Quarto","Casa","Parque","Parque","Parque"],
  "visual":["Pequena luz na mão","História e luz","Luz apaga","Avó e família com luzes","Quarto brilhante","Banco vazio e criança triste","Pote vazio","Caderno e caixa","Desenhos no vento, mãe chega","Mãe escuta; duas luzes","Família compartilha histórias, abraço e rosto em luz quente"],
  "mechanism":"A luz nunca guarda a pessoa falecida nem a traz de volta; escutar e compartilhar mantém as lembranças vivas.",
 },
}
STAGES=["rule"]+["example"]*4+["problem"]+["attempt"]*3+["twist","ending"]
EMOTIONS=["curious","happy","surprised","happy","curious","sad","hopeful","determined","worried","surprised","happy"]

def make_story(key,child,style,target,wpm=155):
    t=TEMPLATES[key]
    # Reserve the hook, four compact examples and a minimum 20s ending. Other beats
    # receive enough time for narration at the configured planning pace.
    floors=[2]+[max(3,math.ceil(len(text.split())*60/wpm+.25)) for text in t["texts"][1:5]]
    floors += [math.ceil(len(text.split())*60/wpm+.4) for text in t["texts"][5:]]
    floors[10]=max(20,floors[10])
    for i in (7,8):floors[i]=max(floors[i],floors[i-1]+1)
    if sum(floors)>target:raise ValueError(f"Esta história precisa de pelo menos {sum(floors)}s no ritmo selecionado.")
    weights=[0,0,0,0,0,2,2,3,4,2,3];rest=target-sum(floors)
    extra=[rest*w//sum(weights) for w in weights]
    for i in (10,8,7,6,5,9):
        if sum(extra)==rest:break
        extra[i]+=1
    times=[a+b for a,b in zip(floors,extra)]
    # Defensive allocation if integer remainders exceed the list above.
    times[-1]+=target-sum(times)
    chars=[{"id":"child","name":child,"role":"criança protagonista e narradora","visual":"Criança com camiseta azul e cabelo castanho"},{"id":"loved","name":t["other"],"role":t["role"],"visual":t["character_visual"]}]
    data={"title":t["title"],"rule":t["rule"],"new_rule":t["new_rule"],"synopsis":t["synopsis"],"style":style,"target_duration_seconds":target,"characters":chars,"scenes":[]}
    for i,(stage,text) in enumerate(zip(STAGES,t["texts"])):
        data["scenes"].append({"id":f"s{i+1:02d}","stage":stage,"duration_seconds":times[i],"location":t["locations"][i],"visual_direction":t["visual"][i],"lines":[{"character_id":"child","kind":"narration","emotion":EMOTIONS[i],"text":text}]})
    return Story.model_validate(data)

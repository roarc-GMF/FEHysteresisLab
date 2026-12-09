"""Stable English names for public tables; internal project keys stay compatible."""

import re

TOKENS = dict(
    (
        pair.split('=')
        for pair in '\nmais=positive menos=negative media=mean semiabertura=half_width centro=center\namostra=sample arquivo=file pasta=folder nome=name ajuste=fit ajustes=fits\nparametro=parameter parametros=parameters ramo=branch ramos=branches\nfundo=background fundos=backgrounds pico=peak picos=peaks restante=remainder\nconjunto=joint condutivo=conductive diel=dielectric curva=curve curvas=curves\nperiodo=period ciclo=cycle ciclos=cycles acumulado=accumulated ciclo_acumulado=accumulated_cycles\naltura=height inclinacao=slope predito=predicted diferenca=difference\nduracao=duration desbalanco=imbalance extrapolado=extrapolated\nobservacoes=notes avisos=warnings origem=source tipo=type rotulo=label\nconducao=conduction largura=width carga=charge absoluta=absolute\nassinado=signed armazenada=charging recuperavel=recoverable dissipada=dissipated\nenergia=energy aparente=apparent fechamento=closure caminho=path fechado=closed\nsigma=sigma epsilon=epsilon graos=degrees graus=deg covariancia=covariance\nmatriz=matrix comum=common independente=independent efetiva=effective efetivo=effective\nestimativa=estimate estimado=estimated livre=free livres=free aux=auxiliary\nauxiliar=auxiliary ajustaveis=adjustable sensibilidade=sensitivity\nregiao=region regioes=regions grupo=group familia=family saida=output\ncampo=field tensao=voltage polarizacao=polarization frequencia=frequency\ncabecalho=header constante=constant criterio=criterion derivada=derivative\nespessura=thickness escala=scale eixo=axis eixos=axes fator=factor ganho=gain\nintegrada=integrated filtrada=filtered medida=measurement medido=measured\nmedidos=measured medidas=measurements solicitado=requested solicitado=requested\nmovel=moving original=original originais=original pontos=points erro=error\nerros=errors forma=profile suporte=support subtracao=subtraction resolvido=resolved\nresolvidos=resolved incerto=uncertain soma=sum inicial=initial refinado=refined\nconfiguracao=settings confirmado=confirmed confirmados=confirmed aprovado=approved\nnotas=notes formato=format graus=deg fracao=fraction cauda=tail direita=right\nesquerda=left proeminencia=prominence suave=smoothed bruta=raw bruto=raw\nparcial=partial padrao=default diferencas=differences referencia=reference\nresiduo=residual ruido=noise tem=has sem=without nao=not em=at por=per\nfora=outside maxabs=maxabs completo=complete condicao=condition\nfalta=missing menor=smaller maior=larger somente=only usuario=user\nproem=prominence suggested=suggested sugerido=suggested descarte=discard\nsolicitado=requested taxa=rate desvio=deviation variavel=variable\nentrada=input fonte=source cond=conduction unicos=unique\nreconstrucao=reconstruction entrada=input altura=height\nfundo_JE=JE_background fundo_avancado=advanced_background polarizacao=polarization\nresiduo=residual convencao=convention aplicado=applied diagnostic=diagnostic\n'.split()
    )
)
TOKENS.update(
    dict(
        pair.split('=')
        for pair in 'modulo=absolute jbruta=J_raw ciclagem=cycling modo=mode modelo=model modelos=models tempo=time resto=remainder dentro=inside coluna=column hipotese=assumption grau=degree meia=half assimetria=asymmetry centrada=centered componente=component componentes=components integrais=integrals intercepto=intercept negativo=negative positivo=positive usado=used valor=value comparacao=comparison rel=relative periodo=period'.split()
    )
)
TOKENS['avancado'] = 'advanced'
SPECIAL = {
    'ganho_tensao': 'input_field_multiplier_to_V_per_m',
    'ganho_carga': 'input_polarization_multiplier_to_C_per_m2',
    'ganho_tempo': 'input_time_multiplier_to_s',
    'modo_tensao': 'input_field_source',
    'fonte_polarizacao': 'input_polarization_source',
    'V_amplitude_medida_V': 'V_amplitude_derived_V',
    'Vpp_medido_V': 'V_peak_to_peak_derived_V',
    'amostra': 'sample',
    'ciclo_acumulado': 'accumulated_cycles',
    'tempo_s': 'time_s',
    'fase': 'phase',
    'ramo': 'branch',
    'W_dissipada_aparente_Jcm3': 'W_dissipated_apparent_Jcm3',
    'eta_energia_mais_pct': 'energy_efficiency_positive_pct',
    'eta_energia_menos_pct': 'energy_efficiency_negative_pct',
    'eta_energia_media_pct': 'energy_efficiency_mean_pct',
    'eta_energia_mais_se_pct': 'energy_efficiency_positive_se_pct',
    'eta_energia_menos_se_pct': 'energy_efficiency_negative_se_pct',
    'eta_energia_media_se_pct': 'energy_efficiency_mean_se_pct',
}


def english_column(name):
    name = str(name)
    if name.startswith('marker:'):
        _, key, unit = name.split(':', 2)
        return 'marker_' + key + ('_' + re.sub('[^a-zA-Z0-9]+', '_', unit).strip('_') if unit else '')
    if name in SPECIAL:
        return SPECIAL[name]
    return '_'.join((TOKENS.get(token.lower(), token) for token in name.split('_')))


def export_frame(frame):
    frame = frame.drop(columns=['cref_nF'], errors='ignore')
    out = frame.copy()
    names = [english_column(c) for c in out.columns]
    if len(set(names)) != len(names):
        raise ValueError(
            'Two exported columns would have the same English name. Choose distinct marker names or units.'
        )
    for column in frame.columns:
        if str(column).startswith(('coluna_', 'parametro')):
            out[column] = out[column].map(lambda x: english_column(x) if isinstance(x, str) else x)
    if 'modo_tensao' in out:
        out['modo_tensao'] = 'electric_field_column'
    if 'fonte_polarizacao' in out:
        out['fonte_polarizacao'] = 'polarization_column'
    out.columns = names
    return out

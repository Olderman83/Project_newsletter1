from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.core.paginator import Paginator
from django.core.cache import cache
from django.utils import timezone
from django.db.models import Count, Q
from django.views.generic import DetailView, ListView
from django.urls import reverse_lazy
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin

from .models import Recipient, Message, Mailing, Attempt
from .forms import RecipientForm, MessageForm, MailingForm
from .tasks import send_mailing


class StaffRequiredMixin(UserPassesTestMixin):
    """Миксин для проверки прав менеджера"""

    def test_func(self):
        return self.request.user.is_staff


# Главная страница
@login_required
def index(request):
    """Главная страница с общей статистикой"""
    # Получаем статистику из кеша
    cache_key = f'index_stats_{request.user.id}'
    stats = cache.get(cache_key)

    if stats is None:
        # Для обычного пользователя - только его рассылки
        # Для менеджера - все рассылки
        if request.user.is_staff:
            mailings = Mailing.objects.all()
        else:
            mailings = Mailing.objects.filter(owner=request.user)

        total_mailings = mailings.count()

        # Активные рассылки
        now = timezone.now()
        active_mailings = mailings.filter(
            start_time__lte=now,
            end_time__gte=now,
            is_active=True
        ).count()

        # Уникальные получатели
        if request.user.is_staff:
            unique_recipients = Recipient.objects.values('email').distinct().count()
        else:
            unique_recipients = Recipient.objects.filter(
                owner=request.user
            ).values('email').distinct().count()

        stats = {
            'total_mailings': total_mailings,
            'active_mailings': active_mailings,
            'unique_recipients': unique_recipients,
        }

        # Кешируем на 5 минут
        cache.set(cache_key, stats, 300)

    context = {
        'total_mailings': stats['total_mailings'],
        'active_mailings': stats['active_mailings'],
        'unique_recipients': stats['unique_recipients'],
    }

    return render(request, 'newsletter/index.html', context)


# Управление получателями
@login_required
def recipient_list(request):
    """Список получателей"""
    if request.user.is_staff:
        recipients = Recipient.objects.all()
    else:
        recipients = Recipient.objects.filter(owner=request.user)

    paginator = Paginator(recipients, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'newsletter/recipient_list.html', {
        'page_obj': page_obj
    })


@login_required
def recipient_create(request):
    """Создание получателя"""
    if request.method == 'POST':
        form = RecipientForm(request.POST)
        if form.is_valid():
            recipient = form.save(commit=False)
            recipient.owner = request.user
            recipient.save()
            messages.success(request, 'Получатель успешно создан')
            return redirect('newsletter:recipient_list')
    else:
        form = RecipientForm()

    return render(request, 'newsletter/recipient_form.html', {
        'form': form,
        'title': 'Создание получателя'
    })


@login_required
def recipient_update(request, pk):
    """Редактирование получателя"""
    recipient = get_object_or_404(Recipient, pk=pk)

    # Проверка прав
    if not request.user.is_staff and recipient.owner != request.user:
        messages.error(request, 'У вас нет прав для редактирования этого получателя')
        return redirect('newsletter:recipient_list')

    if request.method == 'POST':
        form = RecipientForm(request.POST, instance=recipient)
        if form.is_valid():
            form.save()
            messages.success(request, 'Получатель успешно обновлен')
            return redirect('newsletter:recipient_list')
    else:
        form = RecipientForm(instance=recipient)

    return render(request, 'newsletter/recipient_form.html', {
        'form': form,
        'title': 'Редактирование получателя'
    })


@login_required
def recipient_delete(request, pk):
    """Удаление получателя"""
    recipient = get_object_or_404(Recipient, pk=pk)

    if not request.user.is_staff and recipient.owner != request.user:
        messages.error(request, 'У вас нет прав для удаления этого получателя')
        return redirect('newsletter:recipient_list')

    if request.method == 'POST':
        recipient.delete()
        messages.success(request, 'Получатель успешно удален')
        return redirect('newsletter:recipient_list')

    return render(request, 'newsletter/recipient_confirm_delete.html', {
        'object': recipient
    })


# Управление сообщениями
@login_required
def message_list(request):
    """Список сообщений"""
    if request.user.is_staff:
        messages_list = Message.objects.all()
    else:
        messages_list = Message.objects.filter(owner=request.user)

    paginator = Paginator(messages_list, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'newsletter/message_list.html', {
        'page_obj': page_obj
    })


@login_required
def message_create(request):
    """Создание сообщения"""
    if request.method == 'POST':
        form = MessageForm(request.POST)
        if form.is_valid():
            message = form.save(commit=False)
            message.owner = request.user
            message.save()
            messages.success(request, 'Сообщение успешно создано')
            return redirect('newsletter:message_list')
    else:
        form = MessageForm()

    return render(request, 'newsletter/message_form.html', {
        'form': form,
        'title': 'Создание сообщения'
    })


@login_required
def message_update(request, pk):
    """Редактирование сообщения"""
    message = get_object_or_404(Message, pk=pk)

    if not request.user.is_staff and message.owner != request.user:
        messages.error(request, 'У вас нет прав для редактирования этого сообщения')
        return redirect('newsletter:message_list')

    if request.method == 'POST':
        form = MessageForm(request.POST, instance=message)
        if form.is_valid():
            form.save()
            messages.success(request, 'Сообщение успешно обновлено')
            return redirect('newsletter:message_list')
    else:
        form = MessageForm(instance=message)

    return render(request, 'newsletter/message_form.html', {
        'form': form,
        'title': 'Редактирование сообщения'
    })


@login_required
def message_delete(request, pk):
    """Удаление сообщения"""
    message = get_object_or_404(Message, pk=pk)

    if not request.user.is_staff and message.owner != request.user:
        messages.error(request, 'У вас нет прав для удаления этого сообщения')
        return redirect('newsletter:message_list')

    if request.method == 'POST':
        message.delete()
        messages.success(request, 'Сообщение успешно удалено')
        return redirect('newsletter:message_list')

    return render(request, 'newsletter/message_confirm_delete.html', {
        'object': message
    })


# Управление рассылками
class MailingDetailView(LoginRequiredMixin, DetailView):
    """Просмотр одной рассылки с обновлением статуса"""
    model = Mailing
    template_name = 'newsletter/mailing_detail.html'
    context_object_name = 'mailing'

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        obj.update_status()  # Обновляем статус при просмотре
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Статистика попыток для этой рассылки
        attempts = self.object.attempts.all()
        context['total_attempts'] = attempts.count()
        context['success_attempts'] = attempts.filter(status='success').count()
        context['failed_attempts'] = attempts.filter(status='failed').count()
        return context


@login_required
def mailing_list(request):
    """Список рассылок"""
    if request.user.is_staff:
        mailings = Mailing.objects.all()
    else:
        mailings = Mailing.objects.filter(owner=request.user)

    # Обновляем статусы всех рассылок
    for mailing in mailings:
        mailing.update_status()

    paginator = Paginator(mailings, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'newsletter/mailing_list.html', {
        'page_obj': page_obj
    })


@login_required
def mailing_create(request):
    """Создание рассылки"""
    if request.method == 'POST':
        form = MailingForm(request.user, request.POST)
        if form.is_valid():
            mailing = form.save(commit=False)
            mailing.owner = request.user
            mailing.status = 'created'
            mailing.save()
            form.save_m2m()  # Сохраняем связи многие-ко-многим
            messages.success(request, 'Рассылка успешно создана')
            return redirect('newsletter:mailing_list')
    else:
        form = MailingForm(request.user)

    return render(request, 'newsletter/mailing_form.html', {
        'form': form,
        'title': 'Создание рассылки'
    })


@login_required
def mailing_update(request, pk):
    """Редактирование рассылки"""
    mailing = get_object_or_404(Mailing, pk=pk)

    if not request.user.is_staff and mailing.owner != request.user:
        messages.error(request, 'У вас нет прав для редактирования этой рассылки')
        return redirect('newsletter:mailing_list')

    if request.method == 'POST':
        form = MailingForm(request.user, request.POST, instance=mailing)
        if form.is_valid():
            mailing = form.save()
            messages.success(request, 'Рассылка успешно обновлена')
            return redirect('newsletter:mailing_list')
    else:
        form = MailingForm(request.user, instance=mailing)

    return render(request, 'newsletter/mailing_form.html', {
        'form': form,
        'title': 'Редактирование рассылки'
    })


@login_required
def mailing_delete(request, pk):
    """Удаление рассылки"""
    mailing = get_object_or_404(Mailing, pk=pk)

    if not request.user.is_staff and mailing.owner != request.user:
        messages.error(request, 'У вас нет прав для удаления этой рассылки')
        return redirect('newsletter:mailing_list')

    if request.method == 'POST':
        mailing.delete()
        messages.success(request, 'Рассылка успешно удалена')
        return redirect('newsletter:mailing_list')

    return render(request, 'newsletter/mailing_confirm_delete.html', {
        'object': mailing
    })


@login_required
def mailing_send(request, pk):
    """Ручной запуск рассылки"""
    mailing = get_object_or_404(Mailing, pk=pk)

    if not request.user.is_staff and mailing.owner != request.user:
        messages.error(request, 'У вас нет прав для запуска этой рассылки')
        return redirect('newsletter:mailing_list')

    # Обновляем статус перед проверкой
    mailing.update_status()

    if not mailing.can_send():
        messages.error(request, 'Рассылка не может быть отправлена в данный момент')
        return redirect('newsletter:mailing_detail', pk=pk)

    # Запускаем отправку асинхронно (используя Celery)
    # send_mailing.delay(mailing.id)

    # Или синхронно
    from .services import send_mailing_sync
    send_mailing_sync(mailing.id)

    messages.success(request, 'Рассылка запущена')
    return redirect('newsletter:mailing_detail', pk=pk)


# Статистика
@login_required
def statistics(request):
    """Статистика рассылок пользователя"""
    if request.user.is_staff:
        mailings = Mailing.objects.all()
    else:
        mailings = Mailing.objects.filter(owner=request.user)

    # Общая статистика
    total_mailings = mailings.count()
    total_recipients = Recipient.objects.filter(
        owner=request.user
    ).count() if not request.user.is_staff else Recipient.objects.count()

    # Статистика попыток
    attempts = Attempt.objects.filter(
        mailing__in=mailings
    )
    total_attempts = attempts.count()
    successful_attempts = attempts.filter(status='success').count()
    failed_attempts = attempts.filter(status='failed').count()

    # Статистика по рассылкам
    mailing_stats = []
    for mailing in mailings:
        mailing_attempts = mailing.attempts.all()
        mailing_stats.append({
            'mailing': mailing,
            'total': mailing_attempts.count(),
            'success': mailing_attempts.filter(status='success').count(),
            'failed': mailing_attempts.filter(status='failed').count(),
        })

    context = {
        'total_mailings': total_mailings,
        'total_recipients': total_recipients,
        'total_attempts': total_attempts,
        'successful_attempts': successful_attempts,
        'failed_attempts': failed_attempts,
        'mailing_stats': mailing_stats,
    }

    return render(request, 'newsletter/statistics.html', context)


# Функции для менеджеров
@login_required
@user_passes_test(lambda u: u.is_staff)
def user_list(request):
    """Список пользователей для менеджеров"""
    from django.contrib.auth import get_user_model
    User = get_user_model()
    users = User.objects.all()

    return render(request, 'newsletter/user_list.html', {
        'users': users
    })


@login_required
@user_passes_test(lambda u: u.is_staff)
def user_toggle_block(request, pk):
    """Блокировка/разблокировка пользователя"""
    from django.contrib.auth import get_user_model
    User = get_user_model()
    user = get_object_or_404(User, pk=pk)

    if user == request.user:
        messages.error(request, 'Вы не можете заблокировать себя')
        return redirect('newsletter:user_list')

    user.is_active = not user.is_active
    user.save()

    status = 'заблокирован' if not user.is_active else 'разблокирован'
    messages.success(request, f'Пользователь {user.username} {status}')

    return redirect('newsletter:user_list')


@login_required
@user_passes_test(lambda u: u.is_staff)
def mailing_toggle_active(request, pk):
    """Отключение/включение рассылки менеджером"""
    mailing = get_object_or_404(Mailing, pk=pk)
    mailing.is_active = not mailing.is_active
    mailing.save()

    status = 'отключена' if not mailing.is_active else 'включена'
    messages.success(request, f'Рассылка #{mailing.id} {status}')

    return redirect('newsletter:mailing_list')
